"""The safety kernel: execution modes, kill switch, live arming and the order guard.

Rules (each has a test):
  * Default is paper. A live-capable mode can be selected only if the server was started with
    GT_ALLOW_LIVE=true, and selecting one does not arm anything.
  * Arming needs a one-time code that is printed to the server log and never returned over HTTP.
    It expires quickly and is stored only as a hash. An armed state expires too, and is cleared
    by the kill switch, by any mode change and by every restart.
  * The kill switch is read from the database on every guard call (no cache), so it stops new
    order submission on the very next call. If its state cannot be read it counts as engaged.
  * Every change and every denial is written to the event log, in the same transaction as the
    state change where there is one.
  * This module imports nothing from the agent, risk, execution or api packages.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Callable, Optional

from sqlalchemy.orm import Session, sessionmaker

from ..db.models import SystemState
from ..events.bus import EventBus
from ..timeutil import iso, parse_iso, utcnow
from .modes import LIVE_CAPABLE, MODE_INFO, Mode, parse_mode

if TYPE_CHECKING:  # type-only: config imports safety.modes, so a runtime import here would be a cycle
    from ..config import Settings

log = logging.getLogger("goldterm.safety")
arm_log = logging.getLogger("goldterm.safety.arm")

SOURCE = "safety"
KEY_MODE = "mode"
KEY_KILL = "kill_switch"
KEY_ARM = "live_arming"
ACCOUNT_KINDS = ("demo", "real", "unknown")

_DEFAULT_ARM = {"armed_until": None, "challenge": None}


class SafetyDenied(Exception):
    """A safety operation was refused. .reasons lists every reason."""

    def __init__(self, reasons) -> None:
        self.reasons = list(reasons)
        super().__init__("; ".join(self.reasons))


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    reasons: tuple
    mode: str
    venue: str


# ---------------------------------------------------------------- pure helpers
def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _clean_reason(reason) -> str:
    if not isinstance(reason, str):
        raise ValueError("a reason must be text")
    cleaned = " ".join(reason.split())
    if not cleaned:
        raise ValueError("a reason is required")
    return cleaned[:500]


def _kill_from(raw) -> dict:
    """Stored kill-switch state. Anything unreadable counts as engaged (fail closed)."""
    if raw is None:
        return {"engaged": False, "reason": None, "since": None, "by": None}
    if not isinstance(raw, dict) or not isinstance(raw.get("engaged"), bool):
        return {"engaged": True, "reason": "kill-switch state is unreadable; failing closed",
                "since": None, "by": "system"}
    return {"engaged": raw["engaged"], "reason": raw.get("reason"), "since": raw.get("since"),
            "by": raw.get("by")}


def _parse_stored_mode(raw):
    """(mode, valid). mode is None when nothing is stored yet."""
    if raw is None:
        return None, True
    try:
        return parse_mode(raw.get("mode")), True
    except (ValueError, AttributeError, TypeError):
        return Mode.ANALYSIS_ONLY, False  # unreadable: the most restrictive mode


def _arm_from(raw) -> dict:
    if not isinstance(raw, dict):
        return dict(_DEFAULT_ARM)
    return {"armed_until": raw.get("armed_until"), "challenge": raw.get("challenge")}


def _armed_until(arm: dict, now: datetime) -> Optional[datetime]:
    raw = arm.get("armed_until")
    if not raw:
        return None
    try:
        until = parse_iso(raw)
    except (TypeError, ValueError):
        return None
    return until if until > now else None


class SafetyKernel:
    def __init__(self, settings: "Settings", session_factory: sessionmaker, bus: EventBus,
                 clock: Optional[Callable[[], datetime]] = None,
                 approval_verifier: Optional[Callable[[str], bool]] = None) -> None:
        self._settings = settings
        self._sf = session_factory
        self._bus = bus
        self._clock = clock or utcnow
        # Default verifier approves nothing. Stage 10 supplies one backed by stored approvals.
        self._verify_approval = approval_verifier or (lambda approval_id: False)
        self._lock = threading.RLock()

    # ------------------------------------------------------------ state access
    @staticmethod
    def _get(session: Session, key: str):
        row = session.get(SystemState, key)
        return None if row is None else row.value

    def _put(self, session: Session, key: str, value: dict) -> None:
        row = session.get(SystemState, key)
        now = self._clock()
        if row is None:
            session.add(SystemState(key=key, value=value, updated_at=now))
        else:
            row.value = value
            row.updated_at = now

    def _snapshot(self):
        """(mode, kill, arm) from one short read transaction."""
        with self._sf() as session:
            stored, _valid = _parse_stored_mode(self._get(session, KEY_MODE))
            mode = self._settings.default_mode if stored is None else stored
            return mode, _kill_from(self._get(session, KEY_KILL)), _arm_from(self._get(session, KEY_ARM))

    def get_mode(self) -> Mode:
        try:
            return self._snapshot()[0]
        except Exception:
            log.exception("cannot read the mode; using the most restrictive one")
            return Mode.ANALYSIS_ONLY

    def is_kill_switch_engaged(self) -> bool:
        try:
            return bool(self._snapshot()[1]["engaged"])
        except Exception:
            log.exception("cannot read the kill switch; failing closed")
            return True

    # ------------------------------------------------------------ arming expiry
    def _expire_arming_if_needed(self) -> None:
        now = self._clock()
        with self._lock:
            with self._sf() as session:
                raw = _arm_from(self._get(session, KEY_ARM)).get("armed_until")
            if not raw or _armed_until({"armed_until": raw}, now) is not None:
                return
            with self._sf.begin() as session:
                current = _arm_from(self._get(session, KEY_ARM))
                if current.get("armed_until") != raw:
                    return  # changed meanwhile
                self._put(session, KEY_ARM, {"armed_until": None, "challenge": current.get("challenge")})
                self._bus.stage(session, SOURCE, "safety.live.expired", "Live arming expired", "warning",
                                {"armed_until": raw})
        self._bus.dispatch()

    # ------------------------------------------------------------ status
    def status(self) -> dict:
        self._expire_arming_if_needed()
        now = self._clock()
        mode, kill, arm = self._snapshot()
        until = _armed_until(arm, now)
        challenge = arm["challenge"]
        pending = False
        if isinstance(challenge, dict):
            try:
                pending = parse_iso(challenge["expires_at"]) > now
            except (KeyError, TypeError, ValueError):
                pending = False
        info = MODE_INFO[mode]
        return {
            "mode": mode.value,
            "mode_info": {"can_signal": info.can_signal, "venue": info.venue,
                          "needs_human_approval": info.needs_human_approval,
                          "description": info.description},
            "default_mode": self._settings.default_mode.value,
            "kill_switch": {"engaged": kill["engaged"], "reason": kill["reason"],
                            "since": kill["since"], "by": kill["by"]},
            "live": {"allowed_by_server": self._settings.allow_live,
                     "real_account_allowed": self._settings.allow_real_account,
                     "mode_is_live_capable": mode in LIVE_CAPABLE,
                     "armed": until is not None,
                     "armed_until": iso(until) if until else None,
                     "challenge_pending": pending},
        }

    # ------------------------------------------------------------ kill switch
    def engage_kill_switch(self, reason: str, actor: str) -> dict:
        reason = _clean_reason(reason)
        now = self._clock()
        with self._lock:
            with self._sf.begin() as session:
                prev = _kill_from(self._get(session, KEY_KILL))
                arm = _arm_from(self._get(session, KEY_ARM))
                was_armed = _armed_until(arm, now) is not None
                if (not prev["engaged"]) or prev["since"] is None:  # new, or the stored record was unreadable
                    self._put(session, KEY_KILL, {"engaged": True, "reason": reason,
                                                  "since": iso(now), "by": actor})
                if arm["armed_until"] or arm["challenge"]:
                    self._put(session, KEY_ARM, dict(_DEFAULT_ARM))
                self._bus.stage(session, SOURCE, "safety.kill_switch.engaged",
                                "Kill switch engaged: " + reason, "critical",
                                {"reason": reason, "actor": actor, "already_engaged": prev["engaged"],
                                 "live_disarmed": was_armed})
        self._bus.dispatch()
        return self.status()

    def release_kill_switch(self, reason: str, actor: str) -> dict:
        reason = _clean_reason(reason)
        now = self._clock()
        with self._lock:
            with self._sf.begin() as session:
                prev = _kill_from(self._get(session, KEY_KILL))
                stored, _valid = _parse_stored_mode(self._get(session, KEY_MODE))
                mode = self._settings.default_mode if stored is None else stored
                reset_from = None
                self._put(session, KEY_KILL, {"engaged": False, "reason": None, "since": None, "by": None})
                if mode in LIVE_CAPABLE:  # live must be selected and armed again on purpose
                    reset_from = mode.value
                    self._put(session, KEY_MODE, {"mode": self._settings.default_mode.value,
                                                  "changed_at": iso(now), "by": actor})
                self._bus.stage(session, SOURCE, "safety.kill_switch.released",
                                "Kill switch released: " + reason, "warning",
                                {"reason": reason, "actor": actor, "was_engaged": prev["engaged"],
                                 "engaged_reason": prev["reason"], "mode_reset_from": reset_from})
        self._bus.dispatch()
        return self.status()

    # ------------------------------------------------------------ mode
    def set_mode(self, mode, actor: str) -> dict:
        new = parse_mode(mode.value if isinstance(mode, Mode) else mode)
        now = self._clock()
        with self._lock:
            reasons = []
            if new in LIVE_CAPABLE:
                if not self._settings.allow_live:
                    reasons.append("live-capable modes are disabled by server configuration "
                                   "(GT_ALLOW_LIVE is not true)")
                if self.is_kill_switch_engaged():
                    reasons.append("the kill switch is engaged")
            if reasons:
                self._bus.publish(SOURCE, "safety.mode.denied",
                                  "Mode change to %s denied: %s" % (new.value, "; ".join(reasons)),
                                  "warning", {"requested": new.value, "reasons": reasons, "actor": actor})
                raise SafetyDenied(reasons)
            with self._sf.begin() as session:
                stored, _valid = _parse_stored_mode(self._get(session, KEY_MODE))
                prev = self._settings.default_mode if stored is None else stored
                if prev != new:
                    arm = _arm_from(self._get(session, KEY_ARM))
                    was_armed = _armed_until(arm, now) is not None
                    self._put(session, KEY_MODE, {"mode": new.value, "changed_at": iso(now), "by": actor})
                    if arm["armed_until"] or arm["challenge"]:  # any mode change disarms
                        self._put(session, KEY_ARM, dict(_DEFAULT_ARM))
                    self._bus.stage(session, SOURCE, "safety.mode.changed",
                                    "Mode changed from %s to %s" % (prev.value, new.value),
                                    "warning" if new in LIVE_CAPABLE else "info",
                                    {"from": prev.value, "to": new.value, "actor": actor,
                                     "live_disarmed": was_armed})
        self._bus.dispatch()
        return self.status()

    # ------------------------------------------------------------ live arming
    def request_arm(self, actor: str) -> dict:
        now = self._clock()
        with self._lock:
            self._expire_arming_if_needed()
            mode, kill, _arm = self._snapshot()
            reasons = self._arming_blockers(mode, kill)
            if reasons:
                self._deny_arming(actor, reasons)
            code = secrets.token_hex(4)
            ttl = self._settings.arm_code_ttl_seconds
            expires = now + timedelta(seconds=ttl)
            with self._sf.begin() as session:
                current = _arm_from(self._get(session, KEY_ARM))
                self._put(session, KEY_ARM, {
                    "armed_until": current["armed_until"],
                    "challenge": {"code_sha256": _sha(code), "expires_at": iso(expires), "attempts": 0}})
                self._bus.stage(session, SOURCE, "safety.live.arm_requested",
                                "Live arming requested; the code is shown in the server log only",
                                "warning", {"actor": actor, "challenge_expires_at": iso(expires)})
            self._bus.dispatch()
            arm_log.warning("LIVE ARM CODE: %s (valid %d s, mode %s). Enter it to arm live trading. "
                            "It is never sent over HTTP.", code, ttl, mode.value)
        return {"challenge_expires_at": iso(expires)}

    def confirm_arm(self, code: str, actor: str) -> dict:
        now = self._clock()
        with self._lock:
            self._expire_arming_if_needed()
            with self._sf.begin() as session:
                mode, kill, arm = self._snapshot_in(session)
                reasons = []
                updated = dict(arm)
                challenge = arm["challenge"]
                if not isinstance(challenge, dict):
                    reasons.append("no arming challenge is pending; request one first")
                else:
                    try:
                        expires = parse_iso(challenge["expires_at"])
                    except (KeyError, TypeError, ValueError):
                        expires = None
                    attempts = challenge.get("attempts", 0)
                    if expires is None or expires <= now:
                        reasons.append("the arming challenge expired; request a new one")
                        updated["challenge"] = None
                    elif not isinstance(attempts, int) or attempts >= self._settings.arm_max_attempts:
                        reasons.append("too many wrong codes; request a new challenge")
                        updated["challenge"] = None
                    elif not hmac.compare_digest(_sha(str(code)), str(challenge.get("code_sha256", ""))):
                        attempts += 1
                        reasons.append("wrong arm code")
                        if attempts >= self._settings.arm_max_attempts:
                            reasons.append("too many wrong codes; the challenge was invalidated")
                            updated["challenge"] = None
                        else:
                            updated["challenge"] = {**challenge, "attempts": attempts}
                reasons.extend(self._arming_blockers(mode, kill))
                if reasons:
                    if updated != arm:
                        self._put(session, KEY_ARM, updated)
                    self._bus.stage(session, SOURCE, "safety.live.arm_denied",
                                    "Live arming denied: " + "; ".join(reasons), "warning",
                                    {"actor": actor, "reasons": reasons})
                    armed = False
                else:
                    until = now + timedelta(seconds=self._settings.arm_ttl_seconds)
                    self._put(session, KEY_ARM, {"armed_until": iso(until), "challenge": None})
                    self._bus.stage(session, SOURCE, "safety.live.armed",
                                    "Live trading armed until %s" % iso(until), "warning",
                                    {"actor": actor, "armed_until": iso(until), "mode": mode.value})
                    armed = True
        self._bus.dispatch()
        if not armed:
            raise SafetyDenied(reasons)
        return self.status()

    def disarm(self, reason: str, actor: str) -> dict:
        reason = _clean_reason(reason)
        now = self._clock()
        with self._lock:
            with self._sf.begin() as session:
                arm = _arm_from(self._get(session, KEY_ARM))
                if arm["armed_until"] or arm["challenge"]:
                    was_armed = _armed_until(arm, now) is not None
                    self._put(session, KEY_ARM, dict(_DEFAULT_ARM))
                    self._bus.stage(session, SOURCE, "safety.live.disarmed",
                                    "Live trading disarmed: " + reason, "warning",
                                    {"reason": reason, "actor": actor, "was_armed": was_armed,
                                     "challenge_dropped": isinstance(arm["challenge"], dict)})
        self._bus.dispatch()
        return self.status()

    def _snapshot_in(self, session: Session):
        stored, _valid = _parse_stored_mode(self._get(session, KEY_MODE))
        mode = self._settings.default_mode if stored is None else stored
        return mode, _kill_from(self._get(session, KEY_KILL)), _arm_from(self._get(session, KEY_ARM))

    def _arming_blockers(self, mode: Mode, kill: dict) -> list:
        reasons = []
        if not self._settings.allow_live:
            reasons.append("live trading is disabled by server configuration (GT_ALLOW_LIVE is not true)")
        if mode not in LIVE_CAPABLE:
            reasons.append("mode %s is not live-capable; select manual_approval or automated_live first"
                           % mode.value)
        if kill["engaged"]:
            reasons.append("the kill switch is engaged")
        return reasons

    def _deny_arming(self, actor: str, reasons: list) -> None:
        self._bus.publish(SOURCE, "safety.live.arm_denied", "Live arming denied: " + "; ".join(reasons),
                          "warning", {"actor": actor, "reasons": reasons})
        raise SafetyDenied(reasons)

    # ------------------------------------------------------------ startup
    def startup_reset(self) -> dict:
        """Run once at startup: a restart never leaves live trading armed or a live mode selected."""
        now = self._clock()
        with self._lock:
            with self._sf.begin() as session:
                stored, valid = _parse_stored_mode(self._get(session, KEY_MODE))
                before = self._settings.default_mode if stored is None else stored
                after = before
                reset_from = None
                if not valid:
                    after, reset_from = Mode.ANALYSIS_ONLY, "unreadable"
                elif before in LIVE_CAPABLE:
                    after, reset_from = self._settings.default_mode, before.value
                if reset_from is not None:
                    self._put(session, KEY_MODE, {"mode": after.value, "changed_at": iso(now), "by": "startup"})
                arm = _arm_from(self._get(session, KEY_ARM))
                was_armed = _armed_until(arm, now) is not None
                if arm["armed_until"] or arm["challenge"]:
                    self._put(session, KEY_ARM, dict(_DEFAULT_ARM))
                kill = _kill_from(self._get(session, KEY_KILL))
                notable = bool(reset_from) or was_armed or kill["engaged"]
                self._bus.stage(session, SOURCE, "safety.startup", "Safety state checked at startup",
                                "warning" if notable else "info",
                                {"mode": after.value, "mode_reset_from": reset_from,
                                 "live_disarmed": was_armed, "kill_switch_engaged": kill["engaged"]})
        self._bus.dispatch()
        return self.status()

    # ------------------------------------------------------------ the guard
    def guard_order_submission(self, venue: str, account_kind: Optional[str] = None,
                               approval_id: Optional[str] = None) -> GuardDecision:
        """Ask this immediately before an order leaves. Fails closed on any error."""
        try:
            decision = self._decide(venue, account_kind, approval_id)
        except Exception:
            log.exception("order guard failed; failing closed")
            decision = GuardDecision(False, ("safety state could not be read; failing closed",),
                                     "unknown", str(venue))
        if not decision.allowed:
            try:
                self._bus.publish(SOURCE, "safety.order_denied",
                                  "Order submission denied: " + "; ".join(decision.reasons), "warning",
                                  {"venue": decision.venue, "mode": decision.mode,
                                   "account_kind": account_kind if account_kind in ACCOUNT_KINDS else "unknown",
                                   "reasons": list(decision.reasons)})
            except Exception:
                log.exception("could not record the denial")
        return decision

    def _decide(self, venue, account_kind, approval_id) -> GuardDecision:
        self._expire_arming_if_needed()
        now = self._clock()
        mode, kill, arm = self._snapshot()
        info = MODE_INFO[mode]
        kind = account_kind if account_kind in ACCOUNT_KINDS else "unknown"
        reasons = []
        if kill["engaged"]:
            reasons.append("the kill switch is engaged" + (": %s" % kill["reason"] if kill["reason"] else ""))
        if venue not in ("paper", "live"):
            reasons.append("unknown venue %r" % (venue,))
        elif info.venue == "none":
            reasons.append("mode %s does not permit order submission" % mode.value)
        elif info.venue != venue:
            reasons.append("mode %s permits %s orders only, not %s" % (mode.value, info.venue, venue))
        elif venue == "live":
            if not self._settings.allow_live:
                reasons.append("live trading is disabled by server configuration (GT_ALLOW_LIVE is not true)")
            if _armed_until(arm, now) is None:
                reasons.append("live trading is not armed, or the arming has expired")
            if kind != "demo" and not self._settings.allow_real_account:
                reasons.append("account kind %r is not permitted: only demo accounts are allowed "
                               "until GT_ALLOW_REAL_ACCOUNT is true" % kind)
            if info.needs_human_approval and not self._approved(approval_id):
                reasons.append("manual approval is required and no valid approval was supplied")
        return GuardDecision(not reasons, tuple(reasons), mode.value, str(venue))

    def _approved(self, approval_id) -> bool:
        if not approval_id:
            return False
        try:
            return bool(self._verify_approval(str(approval_id)))
        except Exception:
            log.exception("approval verifier failed; treating as not approved")
            return False
