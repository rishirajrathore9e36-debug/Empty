// TEST DOUBLES. Everything in this file exists only for the tests: a pretend backend behind fetch and a
// pretend WebSocket. Nothing under src/ imports it. The real browser run against the real backend is
// scripts/smoke_dashboard.py.
import { vi } from "vitest";
import { TIMEFRAMES } from "../src/api/types";
import type { SocketLike } from "../src/lib/activityStream";
import replies from "./analysisReplies.json";
import macro from "./macroReplies.json";
import { account, candles, event, realHealth, realSafety, realStatus, realTick, symbolSpec } from "./fixtures";

export interface Call {
  method: string;
  path: string;
  headers: Record<string, string>;
  body: unknown;
}

export type Reply = { status?: number; body: unknown };
export type Route = (call: Call) => Reply | Promise<Reply>;

/** A pretend backend. Routes are keyed "GET /api/health" (query string ignored). Unknown routes answer 404. */
export function fakeBackend(routes: Record<string, Route>) {
  const calls: Call[] = [];
  const fetchFn = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const path = String(input);
    const method = init?.method ?? "GET";
    const call: Call = {
      method,
      path,
      headers: (init?.headers ?? {}) as Record<string, string>,
      body: init?.body ? JSON.parse(String(init.body)) : undefined,
    };
    calls.push(call);
    const route = routes[`${method} ${path.split("?")[0]}`];
    if (!route) return new Response(JSON.stringify({ detail: `no route for ${method} ${path}` }), { status: 404 });
    const reply = await route(call);
    return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200, headers: { "Content-Type": "application/json" } });
  };
  return { fetchFn, calls };
}

export class FakeSocket implements SocketLike {
  static instances: FakeSocket[] = [];
  onopen: SocketLike["onopen"] = null;
  onmessage: SocketLike["onmessage"] = null;
  onclose: SocketLike["onclose"] = null;
  onerror: SocketLike["onerror"] = null;
  closed = false;
  constructor(public readonly url: string) {
    FakeSocket.instances.push(this);
  }
  close(): void {
    this.closed = true;
  }
  /** Server side: send a message to the client. */
  send(message: unknown): void {
    this.onmessage?.({ data: typeof message === "string" ? message : JSON.stringify(message) });
  }
  /** Server side: the link drops. */
  drop(): void {
    this.onclose?.();
  }
  static reset(): void {
    FakeSocket.instances = [];
  }
  static get last(): FakeSocket {
    const s = FakeSocket.instances[FakeSocket.instances.length - 1];
    if (!s) throw new Error("no socket was opened");
    return s;
  }
}

export function installBackend(routes: Record<string, Route>) {
  const backend = fakeBackend(routes);
  vi.stubGlobal("fetch", backend.fetchFn);
  FakeSocket.reset();
  vi.stubGlobal("WebSocket", FakeSocket);
  return backend;
}

/** Candle opening times (UTC seconds), one minute apart. */
export const MINUTES = [1796317200, 1796317260, 1796317320, 1796317380, 1796317440];

/** The four events a freshly started backend has stored, oldest first, as GET /api/events returns them. */
export const storedEvents = [
  event(1, "system.startup", "Backend started"),
  event(2, "marketdata.server_offset_changed", "Broker clock offset measured"),
  event(3, "safety.mode.changed", "Mode changed to paper", "warning"),
  event(4, "marketdata.disconnected", "MT5 bridge disconnected", "error"),
];

export const timeframeOf = (call: Call): string => new URL(call.path, "http://backend.test").searchParams.get("timeframe") ?? "M1";

/** Opening times of the candles the recorded analysis covers (SYNTHETIC candles, 15 minutes apart). */
export const RECORDED_TIMES: number[] = replies.overlay_M15.overlay.times;

/**
 * The recorded analysis replies (replies of the real backend code on synthetic candles, see
 * scripts/record_analysis_fixtures.py), served for every timeframe the backend takes. The recording is of M15,
 * so only the timeframe's name is swapped for the others.
 */
function analysisRoutes(): Record<string, Route> {
  const routes: Record<string, Route> = { "GET /api/analysis/mtf": () => ({ body: replies.mtf }) };
  for (const timeframe of TIMEFRAMES) {
    routes[`GET /api/analysis/${timeframe}`] = () => ({ body: { ...replies.analysis_M15, timeframe } });
    routes[`GET /api/analysis/${timeframe}/overlay`] = () => ({ body: { ...replies.overlay_M15, timeframe } });
  }
  return routes;
}

/** The macro replies of the real backend code on SYNTHETIC data (scripts/record_macro_fixtures.py): a working install. */
function macroRoutes(): Record<string, Route> {
  return {
    "GET /api/macro/series": () => ({ body: macro.working_series }),
    "GET /api/macro/calendar": () => ({ body: macro.working_calendar }),
    "GET /api/macro/bias": () => ({ body: macro.working_bias }),
    "GET /api/macro/restriction": () => ({ body: macro.working_restriction }),
  };
}

/** The routes of a backend that is working: every GET answers with a recorded reply. Override per test. */
export function healthyRoutes(over: Record<string, Route> = {}): Record<string, Route> {
  return {
    "GET /api/health": () => ({ body: realHealth }),
    "GET /api/safety": () => ({ body: realSafety }),
    "GET /api/events": () => ({ body: { events: storedEvents, last_seq: 4 } }),
    "GET /api/market/status": () => ({ body: realStatus }),
    "GET /api/market/tick": () => ({ body: realTick }),
    "GET /api/market/symbol": () => ({ body: symbolSpec }),
    "GET /api/market/candles": (call) => ({ body: candles(timeframeOf(call), MINUTES) }),
    "GET /api/market/account": () => ({ body: account }),
    ...analysisRoutes(),
    ...macroRoutes(),
    ...over,
  };
}
