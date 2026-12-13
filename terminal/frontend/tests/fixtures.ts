// realHealth, realTick and realStatus are replies of the real backend, recorded on 2026-12-03 from a real
// MetaTrader 5 demo session at VT Markets (the account login was masked differently). The rest are written
// to match goldterm/api and goldterm/marketdata and are checked against the live backend by
// scripts/smoke_dashboard.py.

export const realSafety = {
  mode: "paper",
  mode_info: { can_signal: true, venue: "paper", needs_human_approval: false, description: "Orders go to the simulated paper venue after risk approval." },
  default_mode: "paper",
  kill_switch: { engaged: false, reason: null, since: null, by: null },
  live: { allowed_by_server: false, real_account_allowed: false, mode_is_live_capable: false, armed: false, armed_until: null, challenge_pending: false },
};

export const realHealth = {
  status: "ok",
  version: "0.1.0",
  time_utc: "2026-12-03T14:56:31.931413Z",
  database: { status: "ok", dialect: "sqlite", last_event_seq: 27 },
  safety: realSafety,
  broker: { status: "ok", detail: "MT5 bridge reachable and MT5 connected to the broker", account_kind: "demo", server: "VTMarkets-Demo" },
  market_data: { status: "ok", detail: "ticks are fresh", freshness: "fresh", tick_age_seconds: 0.502, offset_source: "observed" },
  macro: { status: "not_configured", detail: "No macro data provider is configured (GT_MACRO_PROVIDER)." },
  agent: { status: "not_configured", detail: "The Claude agent is not built yet (Stage 7)." },
  trading_ready: { ready: false, blockers: ["execution: not built yet (Stage 10)"] },
};

export const realTick = {
  symbol: "XAUUSD-VIP",
  bid: 3762.9,
  ask: 3763.17,
  last: 0.0,
  spread: 0.27,
  time_server: 1796317400,
  time_utc: "2026-12-03T15:03:20.941000Z",
  age_seconds: 0.499,
  freshness: "fresh",
  usable: true,
  offset_seconds: 7200,
  offset_source: "observed",
  bridge_time_utc: "2026-12-03T15:03:21.440000Z",
};

export const realStatus = {
  state: "connected",
  reason: null,
  detail: null,
  symbol: "XAUUSD-VIP",
  bridge: {
    bridge_version: "0.1.0",
    read_only: true,
    symbols_allowed: ["XAUUSD-VIP"],
    symbol_allowed: true,
    mt5: { build: 6367, company: "MetaQuotes Ltd.", connected: true, detail: null, trade_allowed: true },
  },
  account: { currency: "USD", kind: "demo", login_masked: "****0000", server: "VTMarkets-Demo" },
  server_time: { offset_seconds: 7200, source: "observed", valid_from_server_time: 1796316881, confirmed_recently: true },
  last_known_tick: { bid: 3764.38, ask: 3764.65, time_utc: "2026-12-03T14:56:29.284000Z", age_seconds: 5.1, freshness: "fresh", offset_source: "observed", age_basis: "backend_clock" },
};

export const notConfiguredStatus = {
  state: "not_configured",
  symbol: "XAUUSD",
  detail: "No MT5 bridge is configured (set GT_BRIDGE_URL and GT_BRIDGE_READ_KEY). No price, account or candle data is available.",
  bridge: null,
  account: null,
  server_time: null,
  last_known_tick: null,
};

export const symbolSpec = {
  symbol: "XAUUSD-VIP",
  digits: 2,
  trade_contract_size: 100.0,
  volume_min: 0.01,
  volume_max: 100.0,
  volume_step: 0.01,
  trade_tick_size: 0.01,
  trade_tick_value: 1.0,
  trade_stops_level: 0,
};

export const account = {
  kind: "demo",
  server: "VTMarkets-Demo",
  login_masked: "****0000",
  currency: "USD",
  leverage: 500,
  balance: 10000,
  equity: 10012.5,
  profit: 12.5,
  margin: 150,
  margin_free: 9862.5,
  margin_level: 6675,
  credit: 0,
  trade_allowed: true,
};

export function event(seq: number, type: string, message = `message ${seq}`, level = "info") {
  return { seq, ts: `2026-12-03T14:56:${String(seq % 60).padStart(2, "0")}.000000Z`, source: type.split(".")[0], type, level, message, data: { n: seq } };
}

export function candles(timeframe: string, times: number[], basis: "observed" | "assumed" = "observed") {
  const bars = times.map((time, i) => ({
    time,
    open: 3760 + i,
    high: 3762 + i,
    low: 3758 + i,
    close: 3761 + i,
    tick_volume: 10,
    spread: 27,
    offset_basis: basis,
  }));
  return { symbol: "XAUUSD-VIP", timeframe, count: bars.length, bars, assumed_offset_bars: basis === "assumed" ? bars.length : 0 };
}
