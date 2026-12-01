import json
import logging
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import select

from goldterm.core import build_core
from goldterm.db.models import SystemState
from goldterm.safety.kernel import SafetyDenied
from goldterm.safety.modes import LIVE_CAPABLE, MODE_INFO, Mode
from goldterm.timeutil import iso
from helpers import arm_code_from

ARM_LOGGER = "goldterm.safety.arm"


def arm_live(core, caplog, mode="automated_live"):
    core.kernel.set_mode(mode, "test")
    with caplog.at_level(logging.WARNING, logger=ARM_LOGGER):
        core.kernel.request_arm("test")
    core.kernel.confirm_arm(arm_code_from(caplog), "test")


def event_types(core):
    return [e.type for e in core.bus.read_since(0, limit=1000)]


# ----------------------------------------------------------------- defaults and modes
def test_fresh_install_is_paper_with_the_kill_switch_off_and_nothing_armed(core):
    st = core.kernel.status()
    assert st["mode"] == "paper" and st["default_mode"] == "paper"
    assert st["kill_switch"]["engaged"] is False
    assert st["live"]["armed"] is False and st["live"]["allowed_by_server"] is False


def test_live_capable_modes_are_exactly_the_ones_with_a_live_venue():
    assert LIVE_CAPABLE == {Mode.MANUAL_APPROVAL, Mode.AUTOMATED_LIVE}
    assert {m for m, i in MODE_INFO.items() if i.venue == "paper"} == {Mode.PAPER}


@pytest.mark.parametrize("mode,venue,allowed", [
    (Mode.ANALYSIS_ONLY, "paper", False), (Mode.ANALYSIS_ONLY, "live", False),
    (Mode.SIGNAL_ONLY, "paper", False), (Mode.SIGNAL_ONLY, "live", False),
    (Mode.PAPER, "paper", True), (Mode.PAPER, "live", False),
])
def test_mode_decides_which_venue_may_receive_orders(core, mode, venue, allowed):
    core.kernel.set_mode(mode, "test")
    assert core.kernel.guard_order_submission(venue, "demo").allowed is allowed


def test_a_live_mode_never_sends_to_the_paper_venue(live_core):
    live_core.kernel.set_mode("automated_live", "test")
    d = live_core.kernel.guard_order_submission("paper")
    assert not d.allowed and "permits live orders only" in d.reasons[0]


def test_unknown_venue_is_denied(core):
    d = core.kernel.guard_order_submission("futures")
    assert not d.allowed and any("unknown venue" in r for r in d.reasons)


def test_selecting_a_live_mode_needs_the_server_flag(core):
    with pytest.raises(SafetyDenied) as e:
        core.kernel.set_mode("automated_live", "test")
    assert any("GT_ALLOW_LIVE" in r for r in e.value.reasons)
    assert core.kernel.status()["mode"] == "paper"
    assert "safety.mode.denied" in event_types(core)


def test_unknown_mode_is_a_value_error(core):
    with pytest.raises(ValueError):
        core.kernel.set_mode("turbo", "test")


def test_selecting_a_live_mode_does_not_arm_it(live_core):
    live_core.kernel.set_mode("automated_live", "test")
    st = live_core.kernel.status()
    assert st["live"]["armed"] is False
    assert not live_core.kernel.guard_order_submission("live", "demo").allowed


# ----------------------------------------------------------------- kill switch
def test_kill_switch_takes_effect_on_the_very_next_call(core):
    assert core.kernel.guard_order_submission("paper").allowed
    core.kernel.engage_kill_switch("test halt", "test")
    d = core.kernel.guard_order_submission("paper")
    assert not d.allowed and "kill switch" in d.reasons[0] and "test halt" in d.reasons[0]


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("venue", ["paper", "live"])
def test_an_engaged_kill_switch_denies_every_mode_and_venue(live_core, caplog, mode, venue):
    k = live_core.kernel
    if mode in LIVE_CAPABLE:
        arm_live(live_core, caplog, mode.value)
        assert k.guard_order_submission("live", "demo", "ok").allowed is False or mode is Mode.AUTOMATED_LIVE
    else:
        k.set_mode(mode, "test")
    k.engage_kill_switch("halt", "test")
    assert not k.guard_order_submission(venue, "demo", "ok").allowed


def test_engaging_the_kill_switch_disarms_live_trading(live_core, caplog):
    arm_live(live_core, caplog)
    assert live_core.kernel.guard_order_submission("live", "demo").allowed
    live_core.kernel.engage_kill_switch("halt", "test")
    assert live_core.kernel.status()["live"]["armed"] is False


def test_releasing_does_not_rearm_and_resets_a_live_mode(live_core, caplog):
    arm_live(live_core, caplog)
    live_core.kernel.engage_kill_switch("halt", "test")
    st = live_core.kernel.release_kill_switch("all clear", "test")
    assert st["kill_switch"]["engaged"] is False
    assert st["mode"] == "paper" and st["live"]["armed"] is False
    released = [e for e in live_core.bus.read_since(0) if e.type == "safety.kill_switch.released"][0]
    assert released.data["mode_reset_from"] == "automated_live"
    assert not live_core.kernel.guard_order_submission("live", "demo").allowed


def test_engaging_twice_keeps_the_first_reason(core):
    core.kernel.engage_kill_switch("first", "a")
    core.kernel.engage_kill_switch("second", "b")
    st = core.kernel.status()["kill_switch"]
    assert st["reason"] == "first" and st["by"] == "a"
    engaged = [e for e in core.bus.read_since(0) if e.type == "safety.kill_switch.engaged"]
    assert [e.data["already_engaged"] for e in engaged] == [False, True]


def test_kill_switch_survives_a_restart(settings, clock):
    first = build_core(settings, clock=clock)
    first.kernel.engage_kill_switch("test halt", "test")
    first.close()
    second = build_core(settings, clock=clock)
    second.kernel.startup_reset()
    st = second.kernel.status()
    assert st["kill_switch"]["engaged"] is True and st["kill_switch"]["reason"] == "test halt"
    assert not second.kernel.guard_order_submission("paper").allowed
    second.close()


def test_an_unreadable_kill_switch_record_counts_as_engaged(core, clock):
    with core.session_factory.begin() as session:
        session.add(SystemState(key="kill_switch", value={"engaged": "no"}, updated_at=clock()))
    assert core.kernel.is_kill_switch_engaged() is True
    assert core.kernel.status()["kill_switch"]["engaged"] is True
    assert not core.kernel.guard_order_submission("paper").allowed


def test_an_unreadable_mode_record_falls_back_to_analysis_only(core, clock):
    with core.session_factory.begin() as session:
        session.add(SystemState(key="mode", value={"mode": "turbo"}, updated_at=clock()))
    assert core.kernel.status()["mode"] == "analysis_only"
    assert not core.kernel.guard_order_submission("paper").allowed


def test_a_database_failure_fails_closed(core):
    class Broken:
        def __call__(self, *a, **k):
            raise RuntimeError("db down")

        def begin(self, *a, **k):
            raise RuntimeError("db down")

    core.kernel._sf = Broken()
    assert core.kernel.is_kill_switch_engaged() is True
    d = core.kernel.guard_order_submission("paper")
    assert not d.allowed and "failing closed" in d.reasons[0]
    assert core.kernel.get_mode() is Mode.ANALYSIS_ONLY


def test_reasons_are_required(core):
    with pytest.raises(ValueError):
        core.kernel.engage_kill_switch("   ", "test")


# ----------------------------------------------------------------- live arming
def test_live_needs_arming_even_with_the_flag_and_mode(live_core):
    live_core.kernel.set_mode("automated_live", "test")
    d = live_core.kernel.guard_order_submission("live", "demo")
    assert not d.allowed and any("not armed" in r for r in d.reasons)


def test_arming_flow_and_account_kind(live_core, caplog):
    arm_live(live_core, caplog)
    k = live_core.kernel
    assert k.guard_order_submission("live", "demo").allowed
    for kind in ("real", "unknown", None, "weird"):
        d = k.guard_order_submission("live", kind)
        assert not d.allowed and any("account kind" in r for r in d.reasons), kind


def test_a_real_account_needs_its_own_server_flag(live_settings, clock, caplog):
    core = build_core(replace(live_settings, allow_real_account=True), clock=clock)
    arm_live(core, caplog)
    assert core.kernel.guard_order_submission("live", "real").allowed
    core.close()


def test_requesting_arming_needs_flag_live_mode_and_no_kill_switch(core, live_core):
    with pytest.raises(SafetyDenied) as e:
        core.kernel.request_arm("test")
    assert any("GT_ALLOW_LIVE" in r for r in e.value.reasons)
    with pytest.raises(SafetyDenied) as e:
        live_core.kernel.request_arm("test")          # flag set, but the mode is paper
    assert any("not live-capable" in r for r in e.value.reasons)
    live_core.kernel.set_mode("automated_live", "test")
    live_core.kernel.engage_kill_switch("halt", "test")
    with pytest.raises(SafetyDenied) as e:
        live_core.kernel.request_arm("test")
    assert any("kill switch" in r for r in e.value.reasons)


def test_the_arm_code_is_never_stored_or_published(live_core, caplog):
    arm_live(live_core, caplog)
    code = arm_code_from(caplog)
    stored = json.dumps([e.as_dict() for e in live_core.bus.read_since(0, limit=1000)])
    with live_core.session_factory() as session:
        stored += json.dumps([row.value for row in session.scalars(select(SystemState)).all()])
    assert code not in stored


def test_a_wrong_code_is_refused_and_five_burn_the_challenge(live_core, caplog):
    k = live_core.kernel
    k.set_mode("automated_live", "test")
    with caplog.at_level(logging.WARNING, logger=ARM_LOGGER):
        k.request_arm("test")
    code = arm_code_from(caplog)
    wrong = "ffffffff" if code != "ffffffff" else "eeeeeeee"
    for _ in range(live_core.settings.arm_max_attempts):
        with pytest.raises(SafetyDenied):
            k.confirm_arm(wrong, "test")
    with pytest.raises(SafetyDenied) as e:
        k.confirm_arm(code, "test")                     # the right code no longer works
    assert any("no arming challenge" in r for r in e.value.reasons)
    assert k.status()["live"]["armed"] is False


def test_a_code_works_once(live_core, caplog):
    arm_live(live_core, caplog)
    with pytest.raises(SafetyDenied) as e:
        live_core.kernel.confirm_arm(arm_code_from(caplog), "test")
    assert any("no arming challenge" in r for r in e.value.reasons)


def test_a_challenge_expires(live_core, clock, caplog):
    k = live_core.kernel
    k.set_mode("automated_live", "test")
    with caplog.at_level(logging.WARNING, logger=ARM_LOGGER):
        k.request_arm("test")
    clock.advance(live_core.settings.arm_code_ttl_seconds + 1)
    assert k.status()["live"]["challenge_pending"] is False
    with pytest.raises(SafetyDenied) as e:
        k.confirm_arm(arm_code_from(caplog), "test")
    assert any("expired" in r for r in e.value.reasons)


def test_arming_expires_and_is_recorded_once(live_core, clock, caplog):
    arm_live(live_core, caplog)
    clock.advance(live_core.settings.arm_ttl_seconds - 1)
    assert live_core.kernel.guard_order_submission("live", "demo").allowed
    clock.advance(2)
    d = live_core.kernel.guard_order_submission("live", "demo")
    assert not d.allowed and any("not armed" in r for r in d.reasons)
    live_core.kernel.status()
    assert event_types(live_core).count("safety.live.expired") == 1


def test_any_mode_change_disarms(live_core, caplog):
    arm_live(live_core, caplog, "automated_live")
    live_core.kernel.set_mode("manual_approval", "test")
    assert live_core.kernel.status()["live"]["armed"] is False


def test_disarm_is_audited_and_idempotent(live_core, caplog):
    arm_live(live_core, caplog)
    live_core.kernel.disarm("done for today", "test")
    live_core.kernel.disarm("again", "test")
    assert live_core.kernel.status()["live"]["armed"] is False
    assert event_types(live_core).count("safety.live.disarmed") == 1


def test_a_restart_never_leaves_live_armed_or_selected(live_settings, clock, caplog):
    first = build_core(live_settings, clock=clock)
    arm_live(first, caplog)
    first.close()
    second = build_core(live_settings, clock=clock)
    st = second.kernel.startup_reset()
    assert st["mode"] == "paper" and st["live"]["armed"] is False
    startup = [e for e in second.bus.read_since(0) if e.type == "safety.startup"][0]
    assert startup.data["mode_reset_from"] == "automated_live" and startup.data["live_disarmed"] is True
    second.close()


def test_a_non_live_mode_survives_a_restart(settings, clock):
    first = build_core(settings, clock=clock)
    first.kernel.set_mode("analysis_only", "test")
    first.close()
    second = build_core(settings, clock=clock)
    second.kernel.startup_reset()
    assert second.kernel.status()["mode"] == "analysis_only"
    second.close()


def test_stored_state_cannot_override_the_server_flag(settings, clock):
    """Even if someone edits the database to say live and armed, a server started without
    GT_ALLOW_LIVE still denies live orders."""
    core = build_core(settings, clock=clock)                       # allow_live is False
    with core.session_factory.begin() as session:
        session.add(SystemState(key="mode", value={"mode": "automated_live"}, updated_at=clock()))
        session.add(SystemState(key="live_arming", updated_at=clock(),
                                value={"armed_until": iso(clock() + timedelta(hours=1)), "challenge": None}))
    assert core.kernel.status()["live"]["armed"] is True           # the tampered record reads as armed
    d = core.kernel.guard_order_submission("live", "demo")
    assert not d.allowed and any("GT_ALLOW_LIVE" in r for r in d.reasons)
    core.close()


def test_an_unreadable_arming_record_counts_as_not_armed(live_core, clock):
    live_core.kernel.set_mode("automated_live", "test")
    with live_core.session_factory.begin() as session:
        session.add(SystemState(key="live_arming", value={"armed_until": "garbage", "challenge": None},
                                updated_at=clock()))
    assert live_core.kernel.status()["live"]["armed"] is False
    assert not live_core.kernel.guard_order_submission("live", "demo").allowed


# ----------------------------------------------------------------- manual approval
def test_manual_approval_needs_an_accepted_approval(live_settings, clock, caplog):
    core = build_core(live_settings, clock=clock, approval_verifier=lambda a: a == "A-1")
    arm_live(core, caplog, "manual_approval")
    k = core.kernel
    assert not k.guard_order_submission("live", "demo").allowed
    assert not k.guard_order_submission("live", "demo", "A-2").allowed
    assert k.guard_order_submission("live", "demo", "A-1").allowed
    core.close()


def test_the_default_verifier_approves_nothing(live_core, caplog):
    arm_live(live_core, caplog, "manual_approval")
    assert not live_core.kernel.guard_order_submission("live", "demo", "anything").allowed


def test_a_crashing_verifier_means_not_approved(live_settings, clock, caplog):
    def explode(_id):
        raise RuntimeError("verifier down")

    core = build_core(live_settings, clock=clock, approval_verifier=explode)
    arm_live(core, caplog, "manual_approval")
    assert not core.kernel.guard_order_submission("live", "demo", "A-1").allowed
    core.close()


# ----------------------------------------------------------------- audit
def test_every_denial_is_audited_with_its_reasons(core):
    core.kernel.guard_order_submission("live", "demo")
    denied = [e for e in core.bus.read_since(0) if e.type == "safety.order_denied"]
    assert len(denied) == 1
    assert denied[0].level == "warning" and denied[0].data["venue"] == "live"
    assert denied[0].data["mode"] == "paper" and denied[0].data["reasons"]


def test_an_allowed_order_is_not_logged_as_denied(core):
    assert core.kernel.guard_order_submission("paper").allowed
    assert "safety.order_denied" not in event_types(core)
