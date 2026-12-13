// What the four macro endpoints send (goldterm/api/macro.py), checked at runtime. A value the provider could not
// supply is null or "unavailable" here and stays that way: nothing in this file turns a missing number into zero.
// A reply whose parts contradict each other (an "unavailable" series with a value, a restriction that is
// "restricted" with nothing active) is an error, not something the dashboard repairs.
import { BIASES, type Bias } from "./analysisTypes";
import { ContractError, get, int, list, nullable, num, oneOf, rec, str, type Parser } from "../lib/expect";

export const DATA_STATES = ["ok", "stale", "unavailable"] as const;
export type DataState = (typeof DATA_STATES)[number];

export const IMPACTS = ["high", "medium", "low", "unknown"] as const;
export type Impact = (typeof IMPACTS)[number];

export const SURPRISES = ["above", "below", "in_line"] as const;
export type Surprise = (typeof SURPRISES)[number];

export const DIRECTIONS = ["bullish", "bearish", "neutral", "context", "unavailable"] as const;
export type FactorDirection = (typeof DIRECTIONS)[number];

export const RESTRICTION_STATES = ["clear", "restricted", "unknown"] as const;
export type RestrictionState = (typeof RESTRICTION_STATES)[number];

const nstr = nullable(str);
const nnum = nullable(num);

function fail(at: string, why: string): never {
  throw new ContractError(`${at}: ${why}`);
}

export interface Provider {
  name: string;
  source: string | null;
  notice: string | null;
  terms_url: string | null;
  refresh_seconds: number;
}

function parseProvider(v: unknown, at: string): Provider {
  const o = rec(v, at);
  return {
    name: get(o, "name", str, at),
    source: get(o, "source", nstr, at),
    notice: get(o, "notice", nstr, at),
    terms_url: get(o, "terms_url", nstr, at),
    refresh_seconds: get(o, "refresh_seconds", num, at),
  };
}

// ---- the series ---------------------------------------------------------------------------------

export interface Point {
  period: string;
  value: number;
}

function parsePoint(v: unknown, at: string): Point {
  const o = rec(v, at);
  return { period: get(o, "period", str, at), value: get(o, "value", num, at) };
}

export interface Series {
  id: string;
  label: string;
  unit: string;
  frequency: string;
  role: string;
  note: string | null;
  relevance: string | null;
  max_age_days: number;
  state: DataState;
  reason: string | null;
  source: string | null;
  source_url: string | null;
  fetched_at: string | null;
  latest: Point | null;
  previous: Point | null;
  change: number | null;
  history: Point[];
  skipped_values: number;
}

function parseSeries(v: unknown, at: string): Series {
  const o = rec(v, at);
  const s: Series = {
    id: get(o, "id", str, at),
    label: get(o, "label", str, at),
    unit: get(o, "unit", str, at),
    frequency: get(o, "frequency", str, at),
    role: get(o, "role", str, at),
    note: get(o, "note", nstr, at),
    relevance: get(o, "relevance", nstr, at),
    max_age_days: get(o, "max_age_days", int, at),
    state: get(o, "state", oneOf(DATA_STATES), at),
    reason: get(o, "reason", nstr, at),
    source: get(o, "source", nstr, at),
    source_url: get(o, "source_url", nstr, at),
    fetched_at: get(o, "fetched_at", nstr, at),
    latest: get(o, "latest", nullable(parsePoint), at),
    previous: get(o, "previous", nullable(parsePoint), at),
    change: get(o, "change", nnum, at),
    history: get(o, "history", list(parsePoint), at),
    skipped_values: get(o, "skipped_values", int, at),
  };
  if (s.state === "unavailable") {
    if (s.latest || s.previous || s.change !== null || s.history.length > 0) fail(at, "an unavailable series carries values");
    if (!s.reason) fail(at, "an unavailable series gives no reason");
  } else {
    const last = s.history[s.history.length - 1];
    if (!s.latest || !last) fail(at, `a ${s.state} series has no values`);
    if (last.period !== s.latest.period || last.value !== s.latest.value) fail(at, "the history does not end at the latest value");
    if ((s.previous === null) !== (s.change === null)) fail(at, "the change does not match the previous value");
    if (s.state === "stale" && !s.reason) fail(at, "a stale series gives no reason");
  }
  return s;
}

export interface NotProvided {
  id: string;
  title: string;
  reason: string;
}

export interface SeriesReply {
  provider: Provider;
  series: Series[];
  not_provided: NotProvided[];
  attempted_at: string;
}

export function parseSeriesReply(v: unknown, at = "macro series"): SeriesReply {
  const o = rec(v, at);
  return {
    provider: get(o, "provider", parseProvider, at),
    series: get(o, "series", list(parseSeries), at),
    not_provided: get(
      o,
      "not_provided",
      list((x, p) => {
        const r = rec(x, p);
        return { id: get(r, "id", str, p), title: get(r, "title", str, p), reason: get(r, "reason", str, p) };
      }),
      at,
    ),
    attempted_at: get(o, "attempted_at", str, at),
  };
}

// ---- the calendar -------------------------------------------------------------------------------

export interface CalendarEvent {
  name: string;
  category: string;
  release_time: string;
  impact: Impact;
  actual: number | null;
  forecast: number | null;
  previous: number | null;
  unit: string | null;
  country: string | null;
  released: boolean;
  surprise: Surprise | null;
  relevance: string | null;
}

export function parseEvent(v: unknown, at: string): CalendarEvent {
  const o = rec(v, at);
  const e: CalendarEvent = {
    name: get(o, "name", str, at),
    category: get(o, "category", str, at),
    release_time: get(o, "release_time", str, at),
    impact: get(o, "impact", oneOf(IMPACTS), at),
    actual: get(o, "actual", nnum, at),
    forecast: get(o, "forecast", nnum, at),
    previous: get(o, "previous", nnum, at),
    unit: get(o, "unit", nstr, at),
    country: get(o, "country", nstr, at),
    released: get(o, "released", (x, p) => (typeof x === "boolean" ? x : fail(p, "expected true or false")), at),
    surprise: get(o, "surprise", nullable(oneOf(SURPRISES)), at),
    relevance: get(o, "relevance", nstr, at),
  };
  const both = e.actual !== null && e.forecast !== null;
  if (both !== (e.surprise !== null)) fail(at, "the surprise does not match the actual and the forecast");
  if (both && e.surprise !== (e.actual! > e.forecast! ? "above" : e.actual! < e.forecast! ? "below" : "in_line")) {
    fail(at, "the surprise contradicts the actual and the forecast");
  }
  if (!e.released && e.actual !== null) fail(at, "an event that has not been released has an actual value");
  return e;
}

export interface CalendarBlock {
  state: DataState;
  reason: string | null;
  source: string | null;
  data_timestamp: string | null;
  covers_until: string | null;
  rejected_total: number;
  rejected: { line: number; reason: string }[];
}

function parseCalendarBlock(v: unknown, at: string): CalendarBlock {
  const o = rec(v, at);
  const b: CalendarBlock = {
    state: get(o, "state", oneOf(DATA_STATES), at),
    reason: get(o, "reason", nstr, at),
    source: get(o, "source", nstr, at),
    data_timestamp: get(o, "data_timestamp", nstr, at),
    covers_until: get(o, "covers_until", nstr, at),
    rejected_total: get(o, "rejected_total", int, at),
    rejected: get(
      o,
      "rejected",
      list((x, p) => {
        const r = rec(x, p);
        return { line: get(r, "line", int, p), reason: get(r, "reason", str, p) };
      }),
      at,
    ),
  };
  if (b.state === "unavailable" && !b.reason) fail(at, "an unavailable calendar gives no reason");
  if (b.state === "stale" && !b.reason) fail(at, "a stale calendar gives no reason");
  if (b.rejected.length > b.rejected_total) fail(at, "more rejected rows are listed than were counted");
  return b;
}

export interface CalendarReply {
  calendar: CalendarBlock;
  events: CalendarEvent[];
  window: { from: string; to: string };
  total_events: number;
}

export function parseCalendarReply(v: unknown, at = "macro calendar"): CalendarReply {
  const o = rec(v, at);
  const r: CalendarReply = {
    calendar: get(o, "calendar", parseCalendarBlock, at),
    events: get(o, "events", list(parseEvent), at),
    window: get(o, "window", (x, p) => ({ from: get(rec(x, p), "from", str, p), to: get(rec(x, p), "to", str, p) }), at),
    total_events: get(o, "total_events", int, at),
  };
  if (r.calendar.state === "unavailable" && (r.events.length > 0 || r.total_events > 0)) fail(at, "an unavailable calendar lists events");
  if (r.events.length > r.total_events) fail(at, "more events are shown than the calendar holds");
  return r;
}

// ---- the bias -----------------------------------------------------------------------------------

export interface DataPoint {
  label: string;
  period: string;
  value: number;
  unit: string;
  source: string | null;
}

export interface Factor {
  id: string;
  family: string;
  direction: FactorDirection;
  title: string;
  explanation: string;
  points: DataPoint[];
}

export interface Family {
  family: string;
  label: string;
  vote: number | null;
  weight: number;
  reason: string;
  factors: string[];
}

export interface BiasReply {
  provider: Provider;
  bias: Bias;
  score: number | null;
  voting: number;
  caveat: string;
  families: Family[];
  factors: Factor[];
  upcoming_events: { hours: number; impacts: string[]; calendar_state: DataState; events: CalendarEvent[] };
  computed_at: string;
}

const parseDataPoint = (v: unknown, at: string): DataPoint => {
  const o = rec(v, at);
  return {
    label: get(o, "label", str, at),
    period: get(o, "period", str, at),
    value: get(o, "value", num, at),
    unit: get(o, "unit", str, at),
    source: get(o, "source", nstr, at),
  };
};

const parseFactor = (v: unknown, at: string): Factor => {
  const o = rec(v, at);
  const f: Factor = {
    id: get(o, "id", str, at),
    family: get(o, "family", str, at),
    direction: get(o, "direction", oneOf(DIRECTIONS), at),
    title: get(o, "title", str, at),
    explanation: get(o, "explanation", str, at),
    points: get(o, "points", list(parseDataPoint), at),
  };
  if (f.direction === "unavailable" && f.points.length > 0) fail(at, "an unavailable factor carries data points");
  if ((f.direction === "bullish" || f.direction === "bearish") && f.points.length === 0) fail(at, "a factor with a direction has no data behind it");
  return f;
};

const parseFamily = (v: unknown, at: string): Family => {
  const o = rec(v, at);
  const vote = get(o, "vote", nullable(int), at);
  if (vote !== null && ![-1, 0, 1].includes(vote)) fail(at, "a vote must be -1, 0 or 1");
  return {
    family: get(o, "family", str, at),
    label: get(o, "label", str, at),
    vote,
    weight: get(o, "weight", num, at),
    reason: get(o, "reason", str, at),
    factors: get(o, "factors", list(str), at),
  };
};

export function parseBiasReply(v: unknown, at = "macro bias"): BiasReply {
  const o = rec(v, at);
  const up = get(o, "upcoming_events", rec, at);
  const r: BiasReply = {
    provider: get(o, "provider", parseProvider, at),
    bias: get(o, "bias", oneOf(BIASES), at),
    score: get(o, "score", nnum, at),
    voting: get(o, "voting", int, at),
    caveat: get(o, "caveat", str, at),
    families: get(o, "families", list(parseFamily), at),
    factors: get(o, "factors", list(parseFactor), at),
    upcoming_events: {
      hours: get(up, "hours", int, `${at}.upcoming_events`),
      impacts: get(up, "impacts", list(str), `${at}.upcoming_events`),
      calendar_state: get(up, "calendar_state", oneOf(DATA_STATES), `${at}.upcoming_events`),
      events: get(up, "events", list(parseEvent), `${at}.upcoming_events`),
    },
    computed_at: get(o, "computed_at", str, at),
  };
  if ((r.bias === "insufficient_data") !== (r.score === null)) fail(at, "the score does not match the bias");
  if (r.families.filter((f) => f.vote !== null).length !== r.voting) fail(at, "the number of voting families does not match the families");
  const ids = new Set(r.factors.map((f) => f.id));
  for (const f of r.families) for (const id of f.factors) if (!ids.has(id)) fail(at, `family ${f.family} names a factor that is not listed`);
  return r;
}

// ---- the news restriction -----------------------------------------------------------------------

export interface RestrictionEvent {
  name: string;
  release_time: string;
  impact: Impact;
}

export interface RestrictionReply {
  state: RestrictionState;
  reason: string;
  checked_at: string;
  window: { before_minutes: number; after_minutes: number; impacts: string[] };
  active: RestrictionEvent[];
  restricted_until: string | null;
  next_event: RestrictionEvent | null;
  covers_until: string | null;
}

const parseRestrictionEvent: Parser<RestrictionEvent> = (v, at) => {
  const o = rec(v, at);
  return {
    name: get(o, "name", str, at),
    release_time: get(o, "release_time", str, at),
    impact: get(o, "impact", oneOf(IMPACTS), at),
  };
};

export function parseRestrictionReply(v: unknown, at = "macro restriction"): RestrictionReply {
  const o = rec(v, at);
  const r: RestrictionReply = {
    state: get(o, "state", oneOf(RESTRICTION_STATES), at),
    reason: get(o, "reason", str, at),
    checked_at: get(o, "checked_at", str, at),
    window: get(
      o,
      "window",
      (x, p) => {
        const w = rec(x, p);
        return {
          before_minutes: get(w, "before_minutes", int, p),
          after_minutes: get(w, "after_minutes", int, p),
          impacts: get(w, "impacts", list(str), p),
        };
      },
      at,
    ),
    active: get(o, "active", list(parseRestrictionEvent), at),
    restricted_until: get(o, "restricted_until", nstr, at),
    next_event: get(o, "next_event", nullable(parseRestrictionEvent), at),
    covers_until: get(o, "covers_until", nstr, at),
  };
  if ((r.state === "restricted") !== (r.active.length > 0)) fail(at, "the state does not match the active releases");
  if (r.state === "restricted" && r.restricted_until === null) fail(at, "a restriction has no end time");
  return r;
}
