import { parseAnalysis, parseMtf, parseOverlay } from "./analysisTypes";
import { parseBiasReply, parseCalendarReply, parseRestrictionReply, parseSeriesReply } from "./macroTypes";
import { request } from "./http";
import {
  parseAccount,
  parseCandles,
  parseEventList,
  parseHealth,
  parseMarketStatus,
  parseSafety,
  parseSymbol,
  parseSync,
  parseTick,
  type Timeframe,
} from "./types";
import type { components } from "./openapi.gen";

type ReasonBody = components["schemas"]["ReasonBody"];
type ModeBody = components["schemas"]["ModeBody"];
type SyncBody = components["schemas"]["SyncBody"];

export const api = {
  health: (signal?: AbortSignal) => request("GET", "/api/health", parseHealth, { signal }),
  safety: (signal?: AbortSignal) => request("GET", "/api/safety", parseSafety, { signal }),
  events: (limit: number, signal?: AbortSignal) => request("GET", `/api/events?limit=${limit}`, parseEventList, { signal }),
  marketStatus: (signal?: AbortSignal) => request("GET", "/api/market/status", parseMarketStatus, { signal }),
  tick: (signal?: AbortSignal) => request("GET", "/api/market/tick", parseTick, { signal }),
  symbol: (signal?: AbortSignal) => request("GET", "/api/market/symbol", parseSymbol, { signal }),
  candles: (timeframe: Timeframe, limit: number, signal?: AbortSignal) =>
    request("GET", `/api/market/candles?timeframe=${timeframe}&limit=${limit}`, parseCandles, { signal }),
  // Technical analysis (Stage 5). Read-only, built from the closed candles the backend has stored.
  analysis: (timeframe: Timeframe, limit: number, signal?: AbortSignal) =>
    request("GET", `/api/analysis/${timeframe}?limit=${limit}`, parseAnalysis, { signal }),
  overlay: (timeframe: Timeframe, limit: number, signal?: AbortSignal) =>
    request("GET", `/api/analysis/${timeframe}/overlay?limit=${limit}`, parseOverlay, { signal }),
  multiTimeframe: (limit: number, signal?: AbortSignal) => request("GET", `/api/analysis/mtf?limit=${limit}`, parseMtf, { signal }),
  // Macro intelligence (Stage 6). Read-only. The backend decides when to ask its data provider.
  macroSeries: (signal?: AbortSignal) => request("GET", "/api/macro/series", parseSeriesReply, { signal }),
  macroCalendar: (signal?: AbortSignal) => request("GET", "/api/macro/calendar", parseCalendarReply, { signal }),
  macroBias: (signal?: AbortSignal) => request("GET", "/api/macro/bias", parseBiasReply, { signal }),
  macroRestriction: (signal?: AbortSignal) => request("GET", "/api/macro/restriction", parseRestrictionReply, { signal }),
  account: (token: string, signal?: AbortSignal) => request("GET", "/api/market/account", parseAccount, { token, signal }),
  syncCandles: (token: string, timeframe: Timeframe, count: number) => {
    const body: SyncBody = { timeframe, count };
    return request("POST", "/api/market/candles/sync", parseSync, { token, body });
  },
  engageKillSwitch: (reason: string) => {
    const body: ReasonBody = { reason };
    return request("POST", "/api/safety/kill-switch/engage", parseSafety, { body });
  },
  releaseKillSwitch: (token: string, reason: string) => {
    const body: ReasonBody = { reason };
    return request("POST", "/api/safety/kill-switch/release", parseSafety, { token, body });
  },
  setMode: (token: string, mode: string) => {
    const body: ModeBody = { mode };
    return request("POST", "/api/safety/mode", parseSafety, { token, body });
  },
};
