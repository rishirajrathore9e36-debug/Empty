// The analysis parsers against replies of the real backend code (tests/analysisReplies.json, written by
// scripts/record_analysis_fixtures.py on SYNTHETIC candles, not broker data). The values asserted here are
// read off those replies, so a parser that drops, renames or invents a field fails.
import { describe, expect, it } from "vitest";
import { parseAnalysis, parseMtf, parseOverlay } from "../src/api/analysisTypes";
import replies from "./analysisReplies.json";

const copy = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
type Json = Record<string, any>;

describe("a single timeframe, as the real backend answered", () => {
  it("full analysis keeps every indicator, the structure and the regime", () => {
    const reply = parseAnalysis(replies.analysis_M15);
    expect(reply).toMatchObject({ symbol: "XAUUSD", timeframe: "M15", bars_used: 150, status: "ok", warnings: [] });
    const a = reply.analysis;
    if (!a) throw new Error("the analysis is missing");
    expect(a.as_of).toEqual({ index: 149, time: 1712965500, close_time: 1712966400 });
    expect(a.indicators.ema.map((e) => e.period)).toEqual([9, 20, 50, 100, 200]);
    expect(a.indicators.ema.map((e) => e.value === null)).toEqual([false, false, false, false, true]);
    expect(a.indicators.rsi).toBeCloseTo(49.6561, 4);
    expect(a.indicators.macd.histogram).toBeCloseTo(-1.16859, 4);
    expect(a.indicators.vwap).toEqual({ value: expect.any(Number), applicable: true, basis: "tick volume, restarts at 00:00 UTC" });
    expect(a.structure).toMatchObject({ state: "bullish", pattern: "HH+HL", trend: "bullish" });
    expect(a.structure.last_break).toMatchObject({ kind: "CHoCH", direction: "up", bars_ago: 29 });
    expect(a.structure.dealing_range?.zone).toBe("discount");
    expect(a.structure.open_fair_value_gaps).toHaveLength(4);
    expect(a.structure.open_order_blocks[0]).toMatchObject({ direction: "bullish", trigger: "CHoCH", touched: true });
    expect(a.structure.recent_sweeps).toHaveLength(4);
    expect(a.structure.equal_levels).toHaveLength(1);
    expect(a.regime).toMatchObject({ volatility: "normal", failed_breakout: null });
    expect(a.regime.breakout).toMatchObject({ direction: "up", bars_ago: 23 });
    expect(a.parameters.swing_strength).toBe(3);
    expect(a.parameters.ema_periods).toEqual([9, 20, 50, 100, 200]);
  });

  it("a short history keeps every value that cannot be computed yet as null, never zero", () => {
    const a = parseAnalysis(replies.analysis_warmup).analysis;
    if (!a) throw new Error("the analysis is missing");
    expect(a.bars_used).toBe(12);
    expect(a.indicators.ema.map((e) => e.value === null)).toEqual([false, true, true, true, true]);
    expect(a.indicators.rsi).toBeNull();
    expect(a.indicators.macd).toEqual({ macd: null, signal: null, histogram: null });
    expect(a.indicators.atr).toEqual({ wilder: null, sma: null });
    expect(a.indicators.bollinger.upper).toBeNull();
    expect(a.indicators.adx.adx).toBeNull();
    expect(a.structure).toMatchObject({ state: null, pattern: null, trend: null, last_break: null });
    expect(a.structure.dealing_range).not.toBeNull();
    expect(a.regime).toEqual({ volatility: null, atr_ratio: null, breakout: null, failed_breakout: null });
  });

  it("no stored candles is a reply with no analysis and the backend's own words", () => {
    const reply = parseAnalysis(replies.analysis_empty);
    expect(reply).toMatchObject({ status: "insufficient_data", bars_used: 0, analysis: null, warnings: ["no candles stored for this timeframe"] });
  });
});

describe("the chart overlay, as the real backend answered", () => {
  it("has one value per candle for every EMA, with the warm-up as null", () => {
    const reply = parseOverlay(replies.overlay_M15);
    const o = reply.overlay;
    if (!o) throw new Error("the overlay is missing");
    expect(o.times).toHaveLength(150);
    expect(o.times[1]! - o.times[0]!).toBe(900);
    expect(o.ema.map((e) => e.period)).toEqual([9, 20, 50, 100, 200]);
    expect(o.ema.map((e) => e.values.length)).toEqual([150, 150, 150, 150, 150]);
    expect(o.ema.map((e) => e.values.filter((x) => x === null).length)).toEqual([8, 19, 49, 99, 150]);
  });

  it("lists every swing, break and sweep with its candle's time", () => {
    const o = parseOverlay(replies.overlay_M15).overlay;
    if (!o) throw new Error("the overlay is missing");
    expect([o.swings.length, o.breaks.length, o.sweeps.length, o.equal_levels.length]).toEqual([23, 7, 10, 1]);
    expect(o.swings[0]).toEqual({ kind: "low", time: 1712834100, price: 1990.9849929098164, confirmed_time: 1712836800 });
    expect(o.swings.every((s) => s.confirmed_time > s.time)).toBe(true);
    expect(o.breaks[0]).toMatchObject({ kind: "BOS", direction: "up", time: 1712842200, swing_time: 1712838600 });
    expect(o.dealing_range).toEqual({ high: 2012.118059801324, low: 1982.781652625105, equilibrium: 1997.4498562132144, zone: "discount" });
    expect(o.equal_levels).toEqual([{ side: "high", level: 2012.118059801324 }]);
    expect(o.levels).toMatchObject({ previous_day_high: expect.any(Number), days_back: 1, week_candles: 7 });
  });

  it("agrees with the single-timeframe reply it was recorded next to", () => {
    const o = parseOverlay(replies.overlay_M15).overlay;
    const a = parseAnalysis(replies.analysis_M15).analysis;
    if (!o || !a) throw new Error("a reply is missing");
    expect(o.dealing_range).toMatchObject({ high: a.structure.dealing_range?.high, low: a.structure.dealing_range?.low });
    const last = o.ema.map((e) => e.values[e.values.length - 1]);
    expect(last).toEqual(a.indicators.ema.map((e) => e.value));
    expect(o.times[o.times.length - 1]).toBe(a.as_of.time);
  });

  it("a short history has no levels, and says why", () => {
    const reply = parseOverlay(replies.overlay_warmup);
    expect(reply.status).toBe("ok");
    expect(reply.overlay?.levels).toBeNull();
    expect(reply.warnings).toEqual(["D1: no candles stored, so there are no previous day or week levels"]);
    expect(reply.overlay?.ema.every((e) => e.values.length === 12)).toBe(true);
  });

  it("no stored candles is a reply with no overlay", () => {
    expect(parseOverlay(replies.overlay_empty)).toMatchObject({ status: "insufficient_data", bars_used: 0, overlay: null });
  });
});

describe("the multi-timeframe report, as the real backend answered", () => {
  it("reads every timeframe in the order sent, with each family's vote and its members", () => {
    const r = parseMtf(replies.mtf);
    expect(r.timeframes.map((t) => t.timeframe)).toEqual(["D1", "H4", "H1", "M15", "M5"]);
    expect(r.timeframes.map((t) => t.weight)).toEqual([0.3, 0.25, 0.2, 0.15, 0.1]);
    const h1 = r.timeframes[2]!;
    expect(h1).toMatchObject({ status: "ok", bias: "neutral", role: "intraday bias", volatility: "normal", premium_discount: "premium" });
    expect(h1.families?.trend).toEqual({ vote: 1, members: { ema_stack: 1, macd: 1 } });
    expect(h1.families?.momentum).toEqual({ vote: 0, members: { rsi: 1, stochastic: -1 } });
    expect(h1.trend_strength?.trending).toBe(true);
    expect(h1.structure?.last_break).toMatchObject({ kind: "BOS", direction: "up", bars_ago: 8 });
    expect(r.parameters).toMatchObject({ bias_threshold: 0.4, min_families: 2, weights: { D1: 0.3, M5: 0.1 } });
  });

  it("reads the overall view, the conflicts, the setup and the levels", () => {
    const r = parseMtf(replies.mtf);
    expect(r.overall).toMatchObject({ bias: "neutral", agreement: null, timeframes_used: ["D1", "H4", "H1", "M15", "M5"] });
    expect(r.overall.score).toBeCloseTo(-0.0333, 3);
    expect(r.aligned).toBe(false);
    expect(r.conflicts).toEqual([{ higher: "H4", lower: "M5", higher_bias: "bearish", lower_bias: "bullish" }]);
    expect(r.setup).toMatchObject({ timeframe: "M15", confirm_timeframe: "M5", direction: "bullish", status: "awaiting_confirmation", confirmation: null });
    expect(r.setup.sweep).toMatchObject({ side: "low", bars_ago: 2, of_equal_level: false });
    expect(r.assessment).toEqual({
      code: "setup_neutral_bias_awaiting",
      text: "Potential bullish setup while the overall bias is neutral, not yet confirmed on M5.",
    });
    expect(r.levels?.week_candles).toBe(7);
    expect(r.as_of).toBe(1712966400);
  });

  it("a timeframe with too little data has no bias and gives its reason, not a made-up score", () => {
    const r = parseMtf(replies.mtf_partial);
    const m15 = r.timeframes.find((t) => t.timeframe === "M15")!;
    expect(m15).toMatchObject({ status: "insufficient_data", bias: "insufficient_data", score: null, bars_used: 12 });
    expect(m15.reason).toBe("fewer than 2 families could vote (12 bars)");
    expect(m15.families?.trend).toEqual({ vote: null, members: {} });
    expect(m15.trend_strength).toEqual({ adx: null, trending: null });
    const d1 = r.timeframes[0]!;
    expect(d1).toMatchObject({ timeframe: "D1", bars_used: 0, as_of: null, close: null, families: null, structure: null, reason: "no candles stored for this timeframe" });
    expect(r.overall).toEqual({ bias: "insufficient_data", score: null, agreement: null, timeframes_used: [] });
    expect(r.warnings).toEqual(["D1: no candles stored", "H4: no candles stored", "M5: no candles stored"]);
  });

  it("with nothing stored, there is no time, no levels and the setup is unavailable", () => {
    const r = parseMtf(replies.mtf_empty);
    expect(r).toMatchObject({ as_of: null, levels: null, aligned: false, conflicts: [] });
    expect(r.setup).toMatchObject({ status: "unavailable", direction: null, sweep: null });
    expect(r.assessment.code).toBe("insufficient_data");
  });
});

describe("a reply that does not match the contract is an error, never a default", () => {
  it.each<[string, (r: Json) => void, RegExp]>([
    ["an analysis that went missing while the status says ok", (r) => (r.analysis = null), /does not match the analysis/],
    ["an analysis that came with a status of insufficient_data", (r) => (r.status = "insufficient_data"), /does not match the analysis/],
    ["a text RSI", (r) => (r.analysis.indicators.rsi = "49.6"), /indicators\.rsi: expected a number/],
    ["an EMA period that is not a number", (r) => (r.analysis.indicators.ema.fast = 1), /"fast" is not an EMA period/],
    ["a break of an unknown kind", (r) => (r.analysis.structure.last_break.kind = "MSS"), /last_break\.kind: unexpected value "MSS"/],
    ["a sweep on neither side", (r) => (r.analysis.structure.recent_sweeps[0].side = "middle"), /recent_sweeps\[0\]\.side/],
    ["a missing dealing-range zone", (r) => delete r.analysis.structure.dealing_range.zone, /dealing_range\.zone/],
    ["an unknown timeframe", (r) => (r.timeframe = "M2"), /analysis\.timeframe: unexpected value "M2"/],
    ["a fractional candle count", (r) => (r.bars_used = 1.5), /bars_used: expected a whole number/],
    ["warnings that are not a list", (r) => (r.warnings = "none"), /warnings: expected a list/],
  ])("analysis with %s", (_name, damage, message) => {
    const reply = copy(replies.analysis_M15) as Json;
    damage(reply);
    expect(() => parseAnalysis(reply)).toThrow(message);
  });

  it.each<[string, (r: Json) => void, RegExp]>([
    ["an EMA with one value too few", (r) => r.overlay.ema["20"].pop(), /ema\.20: 149 values for 150 candles/],
    ["times out of order", (r) => r.overlay.times.reverse(), /time order/],
    ["a candle count that disagrees with the candles", (r) => (r.bars_used = 149), /bars_used says 149/],
    ["an overlay that went missing", (r) => (r.overlay = null), /does not match the overlay/],
    ["a swing that is neither a high nor a low", (r) => (r.overlay.swings[0].kind = "mid"), /swings\[0\]\.kind/],
    ["a break with no time", (r) => delete r.overlay.breaks[0].time, /breaks\[0\]\.time/],
    ["a level that is text", (r) => (r.overlay.dealing_range.high = "2012"), /dealing_range\.high/],
    ["an EMA called by a name instead of a period", (r) => (r.overlay.ema.fast = r.overlay.ema["9"]), /not an EMA period/],
  ])("overlay with %s", (_name, damage, message) => {
    const reply = copy(replies.overlay_M15) as Json;
    damage(reply);
    expect(() => parseOverlay(reply)).toThrow(message);
  });

  it.each<[string, (r: Json) => void, RegExp]>([
    ["a record filed under the wrong timeframe", (r) => (r.timeframes.H1.timeframe = "M5"), /timeframes\.H1: the record is for M5/],
    ["a bias with no score", (r) => (r.timeframes.H1.score = null), /does not match the score/],
    ["a score with no bias", (r) => (r.timeframes.M5.status = "insufficient_data"), /does not match the score/],
    ["a vote of two", (r) => (r.timeframes.H1.families.trend.vote = 2), /families\.trend\.vote/],
    ["a bias nobody defined", (r) => (r.overall.bias = "mixed"), /overall\.bias/],
    ["a setup in no known state", (r) => (r.setup.status = "pending"), /setup\.status/],
    ["a missing assessment text", (r) => delete r.assessment.text, /assessment\.text/],
    ["weights that are not numbers", (r) => (r.parameters.weights.D1 = "0.3"), /weights\.D1/],
  ])("multi-timeframe report with %s", (_name, damage, message) => {
    const reply = copy(replies.mtf) as Json;
    damage(reply);
    expect(() => parseMtf(reply)).toThrow(message);
  });

  it("names the field that is wrong, so a failure can be traced to the backend", () => {
    const reply = copy(replies.analysis_M15) as Json;
    reply.analysis.structure.open_order_blocks[0].top = "high";
    expect(() => parseAnalysis(reply)).toThrow(/analysis\.analysis\.structure\.open_order_blocks\[0\]\.top: expected a number/);
  });
});
