import { describe, expect, it } from "vitest";
import {
  parseAccount,
  parseCandles,
  parseEvent,
  parseEventList,
  parseHealth,
  parseMarketStatus,
  parseSafety,
  parseSymbol,
  parseSync,
  parseTick,
} from "../src/api/types";
import { ContractError } from "../src/lib/expect";
import * as fx from "./fixtures";

describe("replies the real backend sent", () => {
  it("health, tick and market status parse with their real values", () => {
    const health = parseHealth(fx.realHealth);
    expect(health.broker.status).toBe("ok");
    expect(health.trading_ready.blockers).toEqual(["execution: not built yet (Stage 10)"]);
    expect(health.safety.mode).toBe("paper");
    const tick = parseTick(fx.realTick);
    expect([tick.bid, tick.ask, tick.spread, tick.freshness, tick.usable]).toEqual([3762.9, 3763.17, 0.27, "fresh", true]);
    const status = parseMarketStatus(fx.realStatus);
    expect(status.server_time).toEqual({ offset_seconds: 7200, source: "observed", confirmed_recently: true });
    expect(status.bridge?.mt5_connected).toBe(true);
    expect(status.last_known_tick?.age_seconds).toBe(5.1);
  });

  it("a status with no bridge keeps every missing part as null", () => {
    const status = parseMarketStatus(fx.notConfiguredStatus);
    expect(status).toMatchObject({ state: "not_configured", bridge: null, account: null, server_time: null, last_known_tick: null, reason: null });
  });
});

describe("a reply that does not match the contract is an error, never a default", () => {
  it.each([
    ["a missing bid", { ...fx.realTick, bid: undefined }],
    ["a text bid", { ...fx.realTick, bid: "3762.9" }],
    ["a null ask", { ...fx.realTick, ask: null }],
    ["an unknown freshness word", { ...fx.realTick, freshness: "fine" }],
    ["a missing usable flag", { ...fx.realTick, usable: undefined }],
  ])("tick with %s", (_name, payload) => {
    expect(() => parseTick(payload)).toThrow(ContractError);
  });

  it("names the field that is wrong", () => {
    expect(() => parseTick({ ...fx.realTick, bid: "x" })).toThrow(/tick\.bid/);
  });

  it("health without safety, or with blockers that are not a list", () => {
    expect(() => parseHealth({ ...fx.realHealth, safety: undefined })).toThrow(ContractError);
    expect(() => parseHealth({ ...fx.realHealth, trading_ready: { ready: false, blockers: "none" } })).toThrow(ContractError);
  });

  it("safety with a missing kill switch", () => {
    expect(() => parseSafety({ ...fx.realSafety, kill_switch: null })).toThrow(ContractError);
  });

  it("events with an unknown level or a fractional sequence number", () => {
    expect(() => parseEvent({ ...fx.event(1, "a.b"), level: "loud" })).toThrow(/level/);
    expect(() => parseEvent({ ...fx.event(1, "a.b"), seq: 1.5 })).toThrow(/seq/);
    expect(parseEvent({ ...fx.event(1, "a.b"), data: undefined }).data).toBeNull();
    expect(parseEventList({ events: [fx.event(3, "a.b")], last_seq: 3 }).last_seq).toBe(3);
  });

  it("candles out of time order, impossible bars and an unknown offset basis", () => {
    expect(parseCandles(fx.candles("M1", [60, 120])).bars).toHaveLength(2);
    expect(parseCandles(fx.candles("M1", [])).bars).toEqual([]);
    expect(() => parseCandles(fx.candles("M1", [120, 60]))).toThrow(/time order/);
    const flat = fx.candles("M1", [60]);
    expect(() => parseCandles({ ...flat, bars: [{ ...flat.bars[0], high: 1 }] })).toThrow(/high and low/);
    expect(() => parseCandles({ ...flat, bars: [{ ...flat.bars[0], offset_basis: "guessed" }] })).toThrow(ContractError);
    expect(() => parseCandles({ ...flat, timeframe: "M2" })).toThrow(ContractError);
  });

  it("a symbol or account field that is absent stays null instead of becoming zero", () => {
    const spec = parseSymbol({ symbol: "XAUUSD-VIP" });
    expect(spec.digits).toBeNull();
    expect(spec.volume_min).toBeNull();
    const acct = parseAccount({ kind: "demo", balance: null });
    expect(acct.balance).toBeNull();
    expect(acct.equity).toBeNull();
    expect(parseAccount(fx.account).margin_free).toBe(9862.5);
  });

  it("a sync result needs its counts", () => {
    expect(parseSync({ timeframe: "M1", received: 5, stored_new: 3 }).stored_new).toBe(3);
    expect(() => parseSync({ timeframe: "M1", received: 5 })).toThrow(ContractError);
  });
});
