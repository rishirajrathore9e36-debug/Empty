// What the backend sends, checked at runtime. Field names are the wire names on purpose, so each
// one can be traced straight to goldterm/api and goldterm/marketdata in the backend.
import { ContractError, bool, get, int, list, nullable, num, oneOf, rec, str, type Rec } from "../lib/expect";

export const LEVELS = ["debug", "info", "warning", "error", "critical"] as const;
export type Level = (typeof LEVELS)[number];

export const FRESHNESS = ["fresh", "delayed", "stale", "clock_error", "unknown"] as const;
export type Freshness = (typeof FRESHNESS)[number];

export const TIMEFRAMES = ["M1", "M5", "M15", "M30", "H1", "H4", "D1"] as const;
export type Timeframe = (typeof TIMEFRAMES)[number];

// ---- activity events -------------------------------------------------------------------------

export interface ActivityEvent {
  seq: number;
  ts: string;
  source: string;
  type: string;
  level: Level;
  message: string;
  data: unknown;
}

export function parseEvent(v: unknown, at = "event"): ActivityEvent {
  const o = rec(v, at);
  return {
    seq: get(o, "seq", int, at),
    ts: get(o, "ts", str, at),
    source: get(o, "source", str, at),
    type: get(o, "type", str, at),
    level: get(o, "level", oneOf(LEVELS), at),
    message: get(o, "message", str, at),
    data: o.data ?? null,
  };
}

export interface EventList {
  events: ActivityEvent[];
  last_seq: number;
}

export function parseEventList(v: unknown, at = "events"): EventList {
  const o = rec(v, at);
  return { events: get(o, "events", list(parseEvent), at), last_seq: get(o, "last_seq", int, at) };
}

// ---- safety ----------------------------------------------------------------------------------

export interface SafetyStatus {
  mode: string;
  mode_info: { can_signal: boolean; venue: string | null; needs_human_approval: boolean; description: string };
  default_mode: string;
  kill_switch: { engaged: boolean; reason: string | null; since: string | null; by: string | null };
  live: {
    allowed_by_server: boolean;
    real_account_allowed: boolean;
    mode_is_live_capable: boolean;
    armed: boolean;
    armed_until: string | null;
    challenge_pending: boolean;
  };
}

export function parseSafety(v: unknown, at = "safety"): SafetyStatus {
  const o = rec(v, at);
  const info = rec(o.mode_info, `${at}.mode_info`);
  const kill = rec(o.kill_switch, `${at}.kill_switch`);
  const live = rec(o.live, `${at}.live`);
  return {
    mode: get(o, "mode", str, at),
    mode_info: {
      can_signal: get(info, "can_signal", bool, `${at}.mode_info`),
      venue: get(info, "venue", nullable(str), `${at}.mode_info`),
      needs_human_approval: get(info, "needs_human_approval", bool, `${at}.mode_info`),
      description: get(info, "description", str, `${at}.mode_info`),
    },
    default_mode: get(o, "default_mode", str, at),
    kill_switch: {
      engaged: get(kill, "engaged", bool, `${at}.kill_switch`),
      reason: get(kill, "reason", nullable(str), `${at}.kill_switch`),
      since: get(kill, "since", nullable(str), `${at}.kill_switch`),
      by: get(kill, "by", nullable(str), `${at}.kill_switch`),
    },
    live: {
      allowed_by_server: get(live, "allowed_by_server", bool, `${at}.live`),
      real_account_allowed: get(live, "real_account_allowed", bool, `${at}.live`),
      mode_is_live_capable: get(live, "mode_is_live_capable", bool, `${at}.live`),
      armed: get(live, "armed", bool, `${at}.live`),
      armed_until: get(live, "armed_until", nullable(str), `${at}.live`),
      challenge_pending: get(live, "challenge_pending", bool, `${at}.live`),
    },
  };
}

// ---- health ----------------------------------------------------------------------------------

export interface Component {
  status: string;
  detail: string | null;
}

function parseComponent(v: unknown, at: string): Component {
  const o = rec(v, at);
  return { status: get(o, "status", str, at), detail: get(o, "detail", nullable(str), at) };
}

export interface Health {
  status: string;
  version: string;
  time_utc: string;
  database: { status: string; dialect: string | null; last_event_seq: number | null };
  safety: SafetyStatus;
  broker: Component;
  market_data: Component;
  macro: Component;
  agent: Component;
  trading_ready: { ready: boolean; blockers: string[] };
}

export function parseHealth(v: unknown, at = "health"): Health {
  const o = rec(v, at);
  const db = rec(o.database, `${at}.database`);
  const ready = rec(o.trading_ready, `${at}.trading_ready`);
  return {
    status: get(o, "status", str, at),
    version: get(o, "version", str, at),
    time_utc: get(o, "time_utc", str, at),
    database: {
      status: get(db, "status", str, `${at}.database`),
      dialect: get(db, "dialect", nullable(str), `${at}.database`),
      last_event_seq: get(db, "last_event_seq", nullable(int), `${at}.database`),
    },
    safety: parseSafety(o.safety, `${at}.safety`),
    broker: parseComponent(o.broker, `${at}.broker`),
    market_data: parseComponent(o.market_data, `${at}.market_data`),
    macro: parseComponent(o.macro, `${at}.macro`),
    agent: parseComponent(o.agent, `${at}.agent`),
    trading_ready: {
      ready: get(ready, "ready", bool, `${at}.trading_ready`),
      blockers: get(ready, "blockers", list(str), `${at}.trading_ready`),
    },
  };
}

// ---- market data -----------------------------------------------------------------------------

export interface Tick {
  symbol: string;
  bid: number;
  ask: number;
  spread: number;
  time_utc: string | null;
  age_seconds: number | null;
  freshness: Freshness;
  usable: boolean;
  offset_seconds: number | null;
  offset_source: string;
}

export function parseTick(v: unknown, at = "tick"): Tick {
  const o = rec(v, at);
  return {
    symbol: get(o, "symbol", str, at),
    bid: get(o, "bid", num, at),
    ask: get(o, "ask", num, at),
    spread: get(o, "spread", num, at),
    time_utc: get(o, "time_utc", nullable(str), at),
    age_seconds: get(o, "age_seconds", nullable(num), at),
    freshness: get(o, "freshness", oneOf(FRESHNESS), at),
    usable: get(o, "usable", bool, at),
    offset_seconds: get(o, "offset_seconds", nullable(num), at),
    offset_source: get(o, "offset_source", str, at),
  };
}

export interface KnownTick {
  bid: number;
  ask: number;
  time_utc: string | null;
  age_seconds: number | null;
  freshness: Freshness;
}

export interface MarketStatus {
  state: string;
  reason: string | null;
  detail: string | null;
  symbol: string;
  bridge: { bridge_version: string; read_only: boolean; mt5_connected: boolean | null } | null;
  account: { kind: string; server: string | null; login_masked: string | null; currency: string | null } | null;
  server_time: {
    offset_seconds: number | null;
    source: string;
    confirmed_recently: boolean;
  } | null;
  last_known_tick: KnownTick | null;
}

export function parseMarketStatus(v: unknown, at = "market status"): MarketStatus {
  const o = rec(v, at);
  const bridge = nullable(rec)(o.bridge, `${at}.bridge`);
  const account = nullable(rec)(o.account, `${at}.account`);
  const st = nullable(rec)(o.server_time, `${at}.server_time`);
  const known = nullable(rec)(o.last_known_tick, `${at}.last_known_tick`);
  return {
    state: get(o, "state", str, at),
    reason: get(o, "reason", nullable(str), at),
    detail: get(o, "detail", nullable(str), at),
    symbol: get(o, "symbol", str, at),
    bridge: bridge && {
      bridge_version: get(bridge, "bridge_version", str, `${at}.bridge`),
      read_only: get(bridge, "read_only", bool, `${at}.bridge`),
      mt5_connected: nullable(bool)(nullable(rec)(bridge.mt5, `${at}.bridge.mt5`)?.connected, `${at}.bridge.mt5.connected`),
    },
    account: account && {
      kind: get(account, "kind", str, `${at}.account`),
      server: get(account, "server", nullable(str), `${at}.account`),
      login_masked: get(account, "login_masked", nullable(str), `${at}.account`),
      currency: get(account, "currency", nullable(str), `${at}.account`),
    },
    server_time: st && {
      offset_seconds: get(st, "offset_seconds", nullable(num), `${at}.server_time`),
      source: get(st, "source", str, `${at}.server_time`),
      confirmed_recently: get(st, "confirmed_recently", bool, `${at}.server_time`),
    },
    last_known_tick: known && {
      bid: get(known, "bid", num, `${at}.last_known_tick`),
      ask: get(known, "ask", num, `${at}.last_known_tick`),
      time_utc: get(known, "time_utc", nullable(str), `${at}.last_known_tick`),
      age_seconds: get(known, "age_seconds", nullable(num), `${at}.last_known_tick`),
      freshness: get(known, "freshness", oneOf(FRESHNESS), `${at}.last_known_tick`),
    },
  };
}

export interface Bar {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  offset_basis: "observed" | "assumed";
}

function parseBar(v: unknown, at: string): Bar {
  const o = rec(v, at);
  const bar: Bar = {
    time: get(o, "time", int, at),
    open: get(o, "open", num, at),
    high: get(o, "high", num, at),
    low: get(o, "low", num, at),
    close: get(o, "close", num, at),
    offset_basis: get(o, "offset_basis", oneOf(["observed", "assumed"] as const), at),
  };
  if (!(bar.low <= Math.min(bar.open, bar.close) && Math.max(bar.open, bar.close) <= bar.high)) {
    throw new ContractError(`${at}: high and low do not contain open and close`);
  }
  return bar;
}

export interface CandleSet {
  symbol: string;
  timeframe: Timeframe;
  count: number;
  bars: Bar[];
  assumed_offset_bars: number;
}

export function parseCandles(v: unknown, at = "candles"): CandleSet {
  const o = rec(v, at);
  const bars = get(o, "bars", list(parseBar), at);
  for (let i = 1; i < bars.length; i++) {
    if ((bars[i] as Bar).time <= (bars[i - 1] as Bar).time) throw new ContractError(`${at}.bars: not in time order`);
  }
  return {
    symbol: get(o, "symbol", str, at),
    timeframe: get(o, "timeframe", oneOf(TIMEFRAMES), at),
    count: get(o, "count", int, at),
    bars,
    assumed_offset_bars: get(o, "assumed_offset_bars", int, at),
  };
}

export interface SymbolSpec {
  symbol: string;
  digits: number | null;
  trade_contract_size: number | null;
  volume_min: number | null;
  volume_max: number | null;
  volume_step: number | null;
  trade_tick_size: number | null;
  trade_tick_value: number | null;
  trade_stops_level: number | null;
}

export function parseSymbol(v: unknown, at = "symbol"): SymbolSpec {
  const o = rec(v, at);
  const n = nullable(num);
  return {
    symbol: get(o, "symbol", str, at),
    digits: get(o, "digits", nullable(int), at),
    trade_contract_size: get(o, "trade_contract_size", n, at),
    volume_min: get(o, "volume_min", n, at),
    volume_max: get(o, "volume_max", n, at),
    volume_step: get(o, "volume_step", n, at),
    trade_tick_size: get(o, "trade_tick_size", n, at),
    trade_tick_value: get(o, "trade_tick_value", n, at),
    trade_stops_level: get(o, "trade_stops_level", n, at),
  };
}

export interface Account {
  kind: string;
  server: string | null;
  login_masked: string | null;
  currency: string | null;
  balance: number | null;
  equity: number | null;
  margin: number | null;
  margin_free: number | null;
}

export function parseAccount(v: unknown, at = "account"): Account {
  const o = rec(v, at);
  const n = nullable(num);
  return {
    kind: get(o, "kind", str, at),
    server: get(o, "server", nullable(str), at),
    login_masked: get(o, "login_masked", nullable(str), at),
    currency: get(o, "currency", nullable(str), at),
    balance: get(o, "balance", n, at),
    equity: get(o, "equity", n, at),
    margin: get(o, "margin", n, at),
    margin_free: get(o, "margin_free", n, at),
  };
}

export interface SyncResult {
  timeframe: string;
  received: number;
  stored_new: number;
}

export function parseSync(v: unknown, at = "sync"): SyncResult {
  const o: Rec = rec(v, at);
  return {
    timeframe: get(o, "timeframe", str, at),
    received: get(o, "received", int, at),
    stored_new: get(o, "stored_new", int, at),
  };
}
