"""Turn macro data into a bias for gold, by written rules. Pure: the data and the clock come in as arguments.

Convention (the same as Stage 5): every family of evidence gets ONE vote, so a family with many series
cannot drown out one with few.

  rates      real yield and nominal yields over `rates_days`: falling is bullish for gold, rising is bearish
  dollar     the broad dollar index over `dollar_days`: weaker dollar is bullish, stronger is bearish
  policy     the Fed's upper target over `policy_days`: a cut is bullish, a hike is bearish
  surprises  releases in the last `surprise_days` where the actual differs from the forecast: hotter
             inflation, stronger jobs or stronger growth than forecast is bearish, weaker is bullish

The overall score is the weighted mean of the families that voted (+1 bullish, -1 bearish, 0 neutral).
A series that is stale or unavailable does not vote. With fewer than `min_families` voting the answer is
"insufficient_data", never a guess. These are rules of thumb about how gold has tended to react, not
forecasts, and the output says so. Nothing here is estimated: each factor lists the data points it used.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Mapping, Optional, Tuple

from .catalog import BY_ID, MISSING_TOPICS
from .types import OK, CalendarData, CalendarEvent, MacroError, SeriesData, require_utc

BULLISH, BEARISH, NEUTRAL, INSUFFICIENT = "bullish", "bearish", "neutral", "insufficient_data"
CONTEXT, UNAVAILABLE_FACTOR = "context", "unavailable"

FAMILIES = ("rates", "dollar", "policy", "surprises")
FAMILY_LABELS = {"rates": "Interest rates", "dollar": "US dollar", "policy": "Fed policy",
                 "surprises": "Data surprises"}

# How a release that came in above its forecast reads for gold. +1: a bigger number is bullish.
_SURPRISE_SIGN = {"cpi": -1, "core_cpi": -1, "ppi": -1, "nfp": -1, "gdp": -1, "unemployment": +1, "fed_rate": -1}

CAVEAT = ("These are written rules of thumb about how gold has tended to react. They are not a forecast "
          "and not advice, and the Risk Engine does not read them.")


@dataclass(frozen=True)
class BiasConfig:
    rates_days: int = 28
    real_yield_pp: float = 0.10        # percentage points
    nominal_yield_pp: float = 0.15
    dollar_days: int = 28
    dollar_pct: float = 0.5
    policy_days: int = 90
    policy_pp: float = 0.10
    surprise_days: int = 14
    weights: Tuple[Tuple[str, float], ...] = (("rates", 0.30), ("dollar", 0.25), ("policy", 0.20),
                                              ("surprises", 0.25))
    threshold: float = 0.4
    min_families: int = 2
    lookback_slack_days: int = 7       # how much older than asked the earlier point may be (holidays, gaps)

    def __post_init__(self) -> None:
        for name in ("rates_days", "dollar_days", "policy_days", "surprise_days"):
            if not 1 <= getattr(self, name) <= 400:
                raise MacroError("%s must be between 1 and 400" % name)
        for name in ("real_yield_pp", "nominal_yield_pp", "dollar_pct", "policy_pp"):
            if not 0 < getattr(self, name) <= 100:
                raise MacroError("%s must be above 0" % name)
        if not 0 < self.threshold <= 1:
            raise MacroError("threshold must be above 0 and at most 1")
        if not 1 <= self.min_families <= len(FAMILIES):
            raise MacroError("min_families must be between 1 and %d" % len(FAMILIES))
        names = [n for n, _ in self.weights]
        if sorted(names) != sorted(FAMILIES) or any(w <= 0 for _, w in self.weights):
            raise MacroError("weights need a positive number for each of: %s" % ", ".join(FAMILIES))
        if not 0 <= self.lookback_slack_days <= 60:
            raise MacroError("lookback_slack_days must be between 0 and 60")

    def weight(self, family: str) -> float:
        return dict(self.weights)[family]


@dataclass(frozen=True)
class DataPoint:
    label: str
    period: str            # the day, or the release time for an event
    value: float
    unit: str
    source: str


@dataclass(frozen=True)
class Factor:
    id: str
    family: str
    direction: str         # bullish | bearish | neutral | context | unavailable
    title: str
    explanation: str
    points: Tuple[DataPoint, ...] = ()


@dataclass(frozen=True)
class FamilyVote:
    family: str
    label: str
    vote: Optional[int]    # +1, 0, -1, or None when nothing could be read
    weight: float
    reason: str
    factors: Tuple[str, ...]


@dataclass(frozen=True)
class MacroBias:
    bias: str
    score: Optional[float]
    voting: int
    families: Tuple[FamilyVote, ...]
    factors: Tuple[Factor, ...]
    caveat: str = CAVEAT


def _fmt(value: float) -> str:
    text = "%.4f" % value
    text = text.rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def _signed(value: float) -> str:
    return ("+" if value > 0 else "") + _fmt(value)


def _direction(vote: Optional[int]) -> str:
    return {1: BULLISH, -1: BEARISH, 0: NEUTRAL}.get(vote, UNAVAILABLE_FACTOR)


def _point(series: SeriesData, obs) -> DataPoint:
    spec = BY_ID.get(series.series_id)
    return DataPoint(spec.label if spec else series.series_id, obs.period, obs.value,
                     spec.unit if spec else "", series.source)


def _why_not(series_id: str, series: Optional[SeriesData]) -> str:
    label = BY_ID[series_id].label if series_id in BY_ID else series_id
    if series is None:
        return "%s: the provider did not report it." % label
    if series.state == OK:
        return "%s: not enough history to compare against." % label
    return "%s is %s: %s." % (label, series.state, (series.reason or "not usable").rstrip("."))


def _change(series: Optional[SeriesData], days: int, slack: int):
    """(earlier, latest) for a series that is usable and reaches back `days` days, else None."""
    if series is None or not series.usable:
        return None
    earlier = series.days_before(days)
    if earlier is None:
        return None
    latest = series.latest
    if (latest.day - earlier.day).days > days + slack:
        return None
    return earlier, latest


def _level_factor(sid: str, family: str, series: Optional[SeriesData], days: int, threshold: float,
                  pct: bool, cfg: BiasConfig) -> Factor:
    spec = BY_ID[sid]
    pair = _change(series, days, cfg.lookback_slack_days)
    if pair is None:
        return Factor("%s_trend" % sid, family, UNAVAILABLE_FACTOR, spec.label, _why_not(sid, series))
    earlier, latest = pair
    delta = latest.value - earlier.value
    if pct:
        if earlier.value == 0:
            return Factor("%s_trend" % sid, family, UNAVAILABLE_FACTOR, spec.label,
                          "%s: the earlier value is zero, so a percentage change is undefined." % spec.label)
        delta = delta / abs(earlier.value) * 100.0
        shown, unit = _signed(round(delta, 2)), "%"
    else:
        shown, unit = _signed(round(delta, 2)), "percentage points"
    vote = 1 if delta <= -threshold else -1 if delta >= threshold else 0
    word = {1: "bullish", -1: "bearish", 0: "neutral"}[vote]
    text = ("%s changed by %s %s over %d days (%s on %s to %s on %s). Rule: a fall of %s %s or more is bullish for "
            "gold, a rise of the same size is bearish, anything smaller is neutral. This reads %s."
            % (spec.label, shown, unit, (latest.day - earlier.day).days, _fmt(earlier.value), earlier.period,
               _fmt(latest.value), latest.period, _fmt(threshold), "%" if pct else "percentage points", word))
    return Factor("%s_trend" % sid, family, _direction(vote), spec.label, text,
                  (_point(series, earlier), _point(series, latest)))


def _vote_of(factor: Factor) -> Optional[int]:
    return {BULLISH: 1, BEARISH: -1, NEUTRAL: 0}.get(factor.direction)


def _family_from_members(family: str, members: List[Factor], weight: float) -> FamilyVote:
    votes = [_vote_of(f) for f in members if _vote_of(f) is not None]
    ids = tuple(f.id for f in members)
    if not votes:
        return FamilyVote(family, FAMILY_LABELS[family], None, weight, "nothing in this family could be read", ids)
    if all(v == 1 for v in votes):
        vote, reason = 1, "every series that could be read points the same way"
    elif all(v == -1 for v in votes):
        vote, reason = -1, "every series that could be read points the same way"
    elif all(v == 0 for v in votes):
        vote, reason = 0, "every series that could be read is flat"
    else:
        vote, reason = 0, "the series disagree, so the family stays neutral"
    return FamilyVote(family, FAMILY_LABELS[family], vote, weight, reason, ids)


def _surprise_factors(calendar: Optional[CalendarData], now: datetime, cfg: BiasConfig) -> Tuple[List[Factor], str]:
    if calendar is None or calendar.state != OK:
        why = "No calendar is loaded." if calendar is None else \
            "The calendar is %s%s." % (calendar.state, (": " + calendar.reason.rstrip(".")) if calendar.reason else "")
        return [Factor("surprises_calendar", "surprises", UNAVAILABLE_FACTOR, "Data surprises", why)], why
    since = now - timedelta(days=cfg.surprise_days)
    found: List[CalendarEvent] = [e for e in calendar.events
                                  if since <= e.release_time <= now and e.category in _SURPRISE_SIGN
                                  and e.actual is not None and e.forecast is not None]
    factors: List[Factor] = []
    for n, event in enumerate(found):
        diff = event.actual - event.forecast
        sign = _SURPRISE_SIGN[event.category]
        vote = 0 if diff == 0 else (sign if diff > 0 else -sign)
        shown = event.release_time.strftime("%Y-%m-%d %H:%M UTC")
        unit = event.unit or ""
        text = ("%s was released on %s: actual %s and forecast %s%s. %s. This reads %s for gold."
                % (event.name, shown, _fmt(event.actual), _fmt(event.forecast), (" (%s)" % unit) if unit else "",
                   "It matched the forecast" if diff == 0 else
                   ("It came in above the forecast by %s" % _fmt(diff) if diff > 0
                    else "It came in below the forecast by %s" % _fmt(-diff)),
                   {1: "bullish", -1: "bearish", 0: "neutral"}[vote]))
        factors.append(Factor("surprise_%d" % n, "surprises", _direction(vote), event.name, text,
                              (DataPoint(event.name + " (actual)", shown, event.actual, unit, calendar.source),
                               DataPoint(event.name + " (forecast)", shown, event.forecast, unit, calendar.source))))
    if not factors:
        text = ("No release in the last %d days had both an actual and a forecast in the calendar." % cfg.surprise_days)
        factors.append(Factor("surprises_none", "surprises", UNAVAILABLE_FACTOR, "Data surprises", text))
        return factors, text
    return factors, ""


def compute_bias(series: Mapping[str, SeriesData], calendar: Optional[CalendarData], now: datetime,
                 cfg: Optional[BiasConfig] = None) -> MacroBias:
    cfg = cfg or BiasConfig()
    now = require_utc(now, "now")
    factors: List[Factor] = []
    votes: List[FamilyVote] = []

    # rates
    rate_factors = [
        _level_factor("real10y", "rates", series.get("real10y"), cfg.rates_days, cfg.real_yield_pp, False, cfg),
        _level_factor("us10y", "rates", series.get("us10y"), cfg.rates_days, cfg.nominal_yield_pp, False, cfg),
        _level_factor("us2y", "rates", series.get("us2y"), cfg.rates_days, cfg.nominal_yield_pp, False, cfg),
    ]
    factors += rate_factors
    votes.append(_family_from_members("rates", rate_factors, cfg.weight("rates")))

    # dollar
    dollar_factor = _level_factor("dollar_broad", "dollar", series.get("dollar_broad"), cfg.dollar_days,
                                  cfg.dollar_pct, True, cfg)
    factors.append(dollar_factor)
    votes.append(_family_from_members("dollar", [dollar_factor], cfg.weight("dollar")))

    # policy
    policy_factor = _level_factor("fed_target_upper", "policy", series.get("fed_target_upper"), cfg.policy_days,
                                  cfg.policy_pp, False, cfg)
    factors.append(policy_factor)
    votes.append(_family_from_members("policy", [policy_factor], cfg.weight("policy")))

    # surprises: several events, one net vote
    surprise_factors, _ = _surprise_factors(calendar, now, cfg)
    factors += surprise_factors
    surprise_votes = [_vote_of(f) for f in surprise_factors if _vote_of(f) is not None]
    if not surprise_votes:
        votes.append(FamilyVote("surprises", FAMILY_LABELS["surprises"], None, cfg.weight("surprises"),
                                "nothing in this family could be read", tuple(f.id for f in surprise_factors)))
    else:
        net = sum(surprise_votes)
        vote = 1 if net > 0 else -1 if net < 0 else 0
        votes.append(FamilyVote("surprises", FAMILY_LABELS["surprises"], vote, cfg.weight("surprises"),
                                "net of %d release%s: %d bullish, %d bearish, %d neutral"
                                % (len(surprise_votes), "" if len(surprise_votes) == 1 else "s",
                                   surprise_votes.count(1), surprise_votes.count(-1), surprise_votes.count(0)),
                                tuple(f.id for f in surprise_factors)))

    # VIX: context only
    vix = series.get("vix")
    if vix is not None and vix.usable:
        latest = vix.latest
        earlier = vix.days_before(cfg.rates_days)
        change = "" if earlier is None else (", against %s on %s" % (_fmt(earlier.value), earlier.period))
        factors.append(Factor("vix_context", "context", CONTEXT, BY_ID["vix"].label,
                              "The VIX was %s on %s%s. Shown for context only: it does not vote." %
                              (_fmt(latest.value), latest.period, change),
                              (_point(vix, latest),) + ((_point(vix, earlier),) if earlier else ())))
    else:
        factors.append(Factor("vix_context", "context", UNAVAILABLE_FACTOR, BY_ID["vix"].label, _why_not("vix", vix)))

    # things nobody supplies, always listed
    for tid, title, why in MISSING_TOPICS:
        factors.append(Factor("missing_" + tid, "context", UNAVAILABLE_FACTOR, title, why))

    voting = [v for v in votes if v.vote is not None]
    if len(voting) < cfg.min_families:
        return MacroBias(INSUFFICIENT, None, len(voting), tuple(votes), tuple(factors))
    total = sum(v.weight for v in voting)
    score = sum(v.vote * v.weight for v in voting) / total
    score = round(score, 6)
    bias = BULLISH if score >= cfg.threshold else BEARISH if score <= -cfg.threshold else NEUTRAL
    return MacroBias(bias, score, len(voting), tuple(votes), tuple(factors))


def upcoming_events(calendar: Optional[CalendarData], now: datetime, hours: int = 72,
                    impacts: Tuple[str, ...] = ("high",)) -> Tuple[CalendarEvent, ...]:
    """Events still to come within `hours`, of the given impacts. Empty when the calendar cannot be read:
    the caller checks the calendar state to tell "none" from "unknown"."""
    now = require_utc(now, "now")
    if calendar is None or calendar.state == "unavailable":
        return ()
    end = now + timedelta(hours=hours)
    return tuple(e for e in calendar.events if now <= e.release_time <= end and e.impact in impacts)
