import { describe, expect, it } from "vitest";
import type { Bar } from "../src/api/types";
import { BAR_COLORS, planUpdate, toChartBar, type ChartBar } from "../src/lib/bars";
import { filterEvents, mergeEvents } from "../src/lib/events";
import { fmtAge, fmtBarsAgo, fmtDaysBefore, fmtChange, fmtIsoUtc, fmtMoney, fmtNumber, fmtOffset, fmtPrice, fmtScore, fmtShare } from "../src/lib/format";
import { parseEvent } from "../src/api/types";
import { event } from "./fixtures";

const ev = (seq: number, type = "system.startup", message = "m", level = "info") => parseEvent(event(seq, type, message, level));

describe("formatting", () => {
  it("prices keep the broker's digits and are never grouped", () => {
    expect(fmtPrice(3762.9, 2)).toBe("3762.90");
    expect(fmtPrice(3762.9, null)).toBe("3762.9");
    expect(fmtPrice(12345.6, 2)).toBe("12345.60");
    expect(fmtPrice(0.27, 2)).toBe("0.27");
    expect(fmtPrice(1.08123, 5)).toBe("1.08123");
  });

  it("ages read plainly", () => {
    expect(fmtAge(0.44)).toBe("0.4 s");
    expect(fmtAge(75)).toBe("1 min 15 s");
    expect(fmtAge(3700)).toBe("1 h 1 min");
    expect(fmtAge(200000)).toBe("2 d");
    expect(fmtAge(null)).toBe("age unknown");
    expect(fmtAge(-3)).toBe("0.0 s");
  });

  it("clock offsets read as UTC offsets", () => {
    expect(fmtOffset(7200)).toBe("UTC+02:00");
    expect(fmtOffset(19800)).toBe("UTC+05:30");
    expect(fmtOffset(-18000)).toBe("UTC-05:00");
  });

  it("money without a currency still has two decimals", () => {
    expect(fmtMoney(5, null)).toBe("5.00");
    expect(fmtMoney(10000, "USD")).toContain("10,000.00");
  });

  it("how long ago a candle was reads plainly, in the singular when it is one", () => {
    expect(fmtBarsAgo(0)).toBe("on the newest candle");
    expect(fmtBarsAgo(1)).toBe("1 candle ago");
    expect(fmtBarsAgo(2)).toBe("2 candles ago");
    expect(fmtBarsAgo(29)).toBe("29 candles ago");
  });

  it("how far a daily candle is from the analysed one reads plainly, in the singular when it is one", () => {
    expect(fmtDaysBefore(1)).toBe("1 day before");
    expect(fmtDaysBefore(3)).toBe("3 days before");
    expect(fmtDaysBefore(612)).toBe("612 days before");
  });

  it("scores carry their sign, and a score that rounds to zero has none", () => {
    expect(fmtScore(1 / 3)).toBe("+0.33");
    expect(fmtScore(-0.0333)).toBe("-0.03");
    expect(fmtScore(-2 / 3)).toBe("-0.67");
    expect(fmtScore(1)).toBe("+1.00");
    expect(fmtScore(-1)).toBe("-1.00");
    expect(fmtScore(0)).toBe("0.00");
    // never "-0.00" and never "+0.00": a score that rounds to nothing is shown as nothing
    expect(fmtScore(-0.001)).toBe("0.00");
    expect(fmtScore(0.004)).toBe("0.00");
    expect(fmtScore(-0)).toBe("0.00");
  });

  it("shares are whole percentages", () => {
    expect(fmtShare(0)).toBe("0%");
    expect(fmtShare(0.4)).toBe("40%");
    expect(fmtShare(0.333)).toBe("33%");
    expect(fmtShare(0.666)).toBe("67%");
    expect(fmtShare(1)).toBe("100%");
  });
});

describe("candles on the chart", () => {
  const bar = (over: Partial<Bar> = {}): Bar => ({ time: 60, open: 1, high: 3, low: 0.5, close: 2, offset_basis: "observed", ...over });

  it("observed candles are plain and assumed ones are hollow with the right edge colour", () => {
    expect(toChartBar(bar())).toEqual({ time: 60, open: 1, high: 3, low: 0.5, close: 2 });
    const up = toChartBar(bar({ offset_basis: "assumed" }));
    expect(up).toMatchObject({ color: "rgba(0,0,0,0)", borderColor: BAR_COLORS.up, wickColor: BAR_COLORS.up });
    const down = toChartBar(bar({ offset_basis: "assumed", close: 0.7 }));
    expect(down.borderColor).toBe(BAR_COLORS.down);
  });

  const b = (time: number, close = 2): ChartBar => ({ time, open: 1, high: 3, low: 0.5, close });

  it.each([
    ["nothing changed", [b(60), b(120)], [b(60), b(120)], { kind: "none" }],
    ["one new candle", [b(60), b(120)], [b(60), b(120), b(180)], { kind: "update", bars: [b(180)] }],
    ["several new candles after a gap in polling", [b(60)], [b(60), b(120), b(180), b(240)], { kind: "update", bars: [b(120), b(180), b(240)] }],
    ["the newest candle changed", [b(60), b(120)], [b(60), b(120, 2.5)], { kind: "update", bars: [b(120, 2.5)] }],
    ["the window slid forward", [b(60), b(120), b(180)], [b(120), b(180), b(240)], { kind: "update", bars: [b(240)] }],
    ["the newest candle is missing from the new data", [b(60), b(120)], [b(60), b(240)], { kind: "reset" }],
    ["older history appeared", [b(120), b(180)], [b(60), b(120), b(180)], { kind: "reset" }],
    ["data went away", [b(60)], [], { kind: "reset" }],
    ["data arrived", [], [b(60)], { kind: "reset" }],
    ["still nothing", [], [], { kind: "none" }],
  ])("%s", (_name, prev, next, expected) => {
    expect(planUpdate(prev, next)).toEqual(expected);
  });
});

describe("events", () => {
  it("merge keeps one entry per sequence number, newest first, and respects the limit", () => {
    const merged = mergeEvents([ev(3), ev(2)], [ev(2, "system.startup", "updated"), ev(5), ev(4)], 4);
    expect(merged.map((e) => e.seq)).toEqual([5, 4, 3, 2]);
    expect(merged[3]?.message).toBe("updated");
    expect(mergeEvents(merged, [ev(6)], 2).map((e) => e.seq)).toEqual([6, 5]);
  });

  it("filters by kind, by minimum level and by text", () => {
    const all = [ev(1, "system.startup", "Backend started"), ev(2, "safety.kill_switch.engaged", "Kill switch engaged", "warning"), ev(3, "marketdata.tick_stale", "The tick is stale", "error")];
    const f = (prefix: string, minLevel: "debug" | "info" | "warning" | "error" | "critical", text = "") => filterEvents(all, { prefix, minLevel, text }).map((e) => e.seq);
    expect(f("", "debug")).toEqual([1, 2, 3]);
    expect(f("safety.", "debug")).toEqual([2]);
    expect(f("", "warning")).toEqual([2, 3]);
    expect(f("", "error")).toEqual([3]);
    expect(f("", "debug", "BACKEND")).toEqual([1]);
    expect(f("", "debug", "marketdata")).toEqual([3]);
    expect(f("agent.", "debug")).toEqual([]);
  });
});


describe("macro number and time formats", () => {
  it("shows a number as received, with thousands separated and no padding or rounding below four decimals", () => {
    expect(fmtNumber(159250)).toBe("159,250");
    expect(fmtNumber(1.8)).toBe("1.8");
    expect(fmtNumber(4.2)).toBe("4.2");
    expect(fmtNumber(0.0001)).toBe("0.0001");
    expect(fmtNumber(-0.15)).toBe("-0.15");
    expect(fmtNumber(23310)).toBe("23,310");
  });

  it("shows a change with its sign, and zero without one", () => {
    expect(fmtChange(0.15)).toBe("+0.15");
    expect(fmtChange(-0.2)).toBe("-0.2");
    expect(fmtChange(150)).toBe("+150");
    expect(fmtChange(0)).toBe("0");
    expect(fmtChange(-0)).toBe("0");
    expect(fmtChange(-0.00001)).toBe("0");
    expect(fmtChange(0.00001)).toBe("0");
  });

  it("shows a backend moment in UTC to the minute, and returns text it cannot read unchanged", () => {
    expect(fmtIsoUtc("2026-12-10T13:30:00Z")).toBe("2026-12-10 13:30 UTC");
    expect(fmtIsoUtc("2026-12-10T19:00:00+05:30")).toBe("2026-12-10 13:30 UTC");
    expect(fmtIsoUtc("not a time")).toBe("not a time");
  });
});
