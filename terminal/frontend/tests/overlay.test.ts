// The planner that decides what the chart draws from an overlay reply, run on the recorded reply of the real
// backend code (synthetic candles, not broker data).
import { describe, expect, it } from "vitest";
import { parseOverlay, type Overlay } from "../src/api/analysisTypes";
import {
  NORMAL_DAYS_BACK,
  NOTHING_CHOSEN,
  OVERLAY_KINDS,
  anyChosen,
  candlesBehind,
  emaLegend,
  emaStyle,
  levelsAreOld,
  planOverlay,
  type OverlayChoice,
} from "../src/lib/overlay";
import replies from "./analysisReplies.json";

const overlay = (): Overlay => {
  const o = parseOverlay(replies.overlay_M15).overlay;
  if (!o) throw new Error("the recorded overlay is missing");
  return o;
};
const only = (kind: (typeof OVERLAY_KINDS)[number]): OverlayChoice => ({ ...NOTHING_CHOSEN, [kind]: true });
const ALL: OverlayChoice = { ema: true, swings: true, breaks: true, liquidity: true, range: true, levels: true };

describe("choosing what to draw", () => {
  it("draws nothing at all until something is chosen", () => {
    const o = overlay();
    expect(anyChosen(NOTHING_CHOSEN)).toBe(false);
    expect(planOverlay(o, o.times, NOTHING_CHOSEN)).toEqual({ lines: [], markers: [], levels: [], offChart: 0 });
    for (const kind of OVERLAY_KINDS) expect(anyChosen(only(kind))).toBe(true);
  });

  it("draws nothing when there are no candles on the chart", () => {
    expect(planOverlay(overlay(), [], ALL)).toEqual({ lines: [], markers: [], levels: [], offChart: 0 });
  });

  it("draws only what was chosen", () => {
    const o = overlay();
    const kinds = (c: OverlayChoice) => {
      const d = planOverlay(o, o.times, c);
      return [d.lines.length > 0, d.markers.length > 0, d.levels.length > 0];
    };
    expect(kinds(only("ema"))).toEqual([true, false, false]);
    expect(kinds(only("swings"))).toEqual([false, true, false]);
    expect(kinds(only("breaks"))).toEqual([true, true, false]);
    expect(kinds(only("liquidity"))).toEqual([false, true, true]);
    expect(kinds(only("range"))).toEqual([false, false, true]);
    expect(kinds(only("levels"))).toEqual([false, false, true]);
  });
});

describe("moving averages", () => {
  it("draw one line per EMA with a value, from its first computable candle, and none for one that has no values yet", () => {
    const o = overlay();
    const draw = planOverlay(o, o.times, only("ema"));
    expect(draw.lines.map((l) => l.id)).toEqual(["ema-9", "ema-20", "ema-50", "ema-100"]);
    expect(draw.lines.map((l) => l.points.length)).toEqual([142, 131, 101, 51]);
    const nine = draw.lines[0]!;
    expect(nine.points[0]!.time).toBe(o.times[8]);
    expect(nine.points[nine.points.length - 1]).toEqual({ time: o.times[149], value: o.ema[0]!.values[149] });
    for (const line of draw.lines) {
      for (let i = 1; i < line.points.length; i++) expect(line.points[i]!.time).toBeGreaterThan(line.points[i - 1]!.time);
    }
  });

  it("draw only on candles that are on the chart", () => {
    const o = overlay();
    const last40 = o.times.slice(-40);
    const draw = planOverlay(o, last40, only("ema"));
    expect(draw.lines.map((l) => l.points.length)).toEqual([40, 40, 40, 40]);
    expect(draw.lines.every((l) => l.points.every((p) => last40.includes(p.time)))).toBe(true);
    const gap = o.times.filter((t) => t !== o.times[100]);
    expect(planOverlay(o, gap, only("ema")).lines[0]!.points.some((p) => p.time === o.times[100])).toBe(false);
  });

  it("have a legend with the latest value and the colour each line is drawn in", () => {
    const o = overlay();
    const legend = emaLegend(o);
    expect(legend.map((e) => e.period)).toEqual([9, 20, 50, 100, 200]);
    expect(legend.map((e) => e.latest === null)).toEqual([false, false, false, false, true]);
    expect(legend[0]!.latest).toBe(o.ema[0]!.values[149]);
    const lines = planOverlay(o, o.times, only("ema")).lines;
    lines.forEach((l, i) => expect(l.color).toBe(legend[i]!.color));
    expect(new Set(legend.map((e) => e.color)).size).toBe(5);
    expect(emaStyle(5)).toEqual(emaStyle(0));
  });
});

describe("swing points", () => {
  it("are marked on their own candle: highs above it, lows below it", () => {
    const o = overlay();
    const draw = planOverlay(o, o.times, only("swings"));
    expect(draw.markers).toHaveLength(23);
    expect(draw.offChart).toBe(0);
    for (const swing of o.swings) {
      const mark = draw.markers.find((m) => m.id === `swing-${swing.kind}-${swing.time}`);
      expect(mark, `swing at ${swing.time}`).toBeDefined();
      expect(mark!.time).toBe(swing.time);
      expect(mark!.position).toBe(swing.kind === "high" ? "aboveBar" : "belowBar");
    }
  });

  it("older than the chart are counted, not drawn", () => {
    const o = overlay();
    const recent = o.times.slice(-60);
    const draw = planOverlay(o, recent, only("swings"));
    const inside = o.swings.filter((s) => recent.includes(s.time)).length;
    expect(draw.markers).toHaveLength(inside);
    expect(inside).toBeLessThan(23);
    expect(draw.offChart).toBe(23 - inside);
  });
});

describe("structure breaks", () => {
  it("are labelled BOS or CHoCH on the candle that broke, with a line at the broken level from the swing", () => {
    const o = overlay();
    const draw = planOverlay(o, o.times, only("breaks"));
    expect(draw.markers.map((m) => m.text)).toEqual(o.breaks.map((b) => b.kind));
    expect(draw.lines).toHaveLength(7);
    const first = o.breaks[0]!;
    expect(first).toMatchObject({ kind: "BOS", direction: "up" });
    const line = draw.lines.find((l) => l.id === `break-up-${first.time}`)!;
    expect(line.points).toEqual([
      { time: first.swing_time, value: first.level },
      { time: first.time, value: first.level },
    ]);
    const mark = draw.markers.find((m) => m.id === line.id)!;
    expect([mark.position, mark.color]).toEqual(["aboveBar", line.color]);
    const down = o.breaks.find((b) => b.direction === "down")!;
    expect(draw.markers.find((m) => m.id === `break-down-${down.time}`)!.position).toBe("belowBar");
    expect(draw.lines.find((l) => l.id === `break-down-${down.time}`)!.color).not.toBe(line.color);
  });

  it("start at the first candle on the chart when the swing is older than the chart", () => {
    const o = overlay();
    const brk = o.breaks[1]!;
    const from = o.times.indexOf(brk.swing_time);
    const to = o.times.indexOf(brk.time);
    expect(to - from).toBeGreaterThan(3);
    const shown = o.times.slice(from + 3);
    const line = planOverlay(o, shown, only("breaks")).lines.find((l) => l.id === `break-up-${brk.time}`)!;
    expect(line.points[0]).toEqual({ time: shown[0], value: brk.level });
    expect(line.points[1]).toEqual({ time: brk.time, value: brk.level });
  });

  it("keep their marker but get no line when the swing is older than the chart and the chart starts at the break", () => {
    const o = overlay();
    const brk = o.breaks[1]!;
    const shown = o.times.slice(o.times.indexOf(brk.time));
    const draw = planOverlay(o, shown, only("breaks"));
    expect(draw.markers.some((m) => m.id === `break-up-${brk.time}`)).toBe(true);
    expect(draw.lines.some((l) => l.id === `break-up-${brk.time}`)).toBe(false);
    expect(draw.lines.every((l) => l.points.length === 2 && l.points[0]!.time < l.points[1]!.time)).toBe(true);
  });

  it("not on the chart are counted, not drawn", () => {
    const o = overlay();
    const shown = o.times.slice(-30);
    const draw = planOverlay(o, shown, only("breaks"));
    const inside = o.breaks.filter((b) => shown.includes(b.time)).length;
    expect(draw.markers).toHaveLength(inside);
    expect(draw.offChart).toBe(7 - inside);
  });
});

describe("liquidity", () => {
  it("marks each sweep on its candle and draws the open equal highs and lows as levels", () => {
    const o = overlay();
    const draw = planOverlay(o, o.times, only("liquidity"));
    expect(draw.markers).toHaveLength(10);
    expect(draw.markers.filter((m) => m.text === "Equal sweep")).toHaveLength(o.sweeps.filter((s) => s.of_equal_level).length);
    expect(draw.markers.filter((m) => m.text === "Sweep")).toHaveLength(o.sweeps.filter((s) => !s.of_equal_level).length);
    for (const sweep of o.sweeps) {
      const mark = draw.markers.find((m) => m.id === `sweep-${sweep.side}-${sweep.time}`)!;
      expect(mark.position).toBe(sweep.side === "high" ? "aboveBar" : "belowBar");
    }
    expect(draw.levels).toEqual([{ id: "equal-high-0", title: "Equal highs", price: o.equal_levels[0]!.level, color: expect.any(String), style: "dotted" }]);
  });
});

describe("the dealing range and the previous day and week", () => {
  it("draw the range's high, equilibrium and low as levels", () => {
    const o = overlay();
    const r = o.dealing_range!;
    expect(planOverlay(o, o.times, only("range")).levels.map((l) => [l.title, l.price])).toEqual([
      ["Range high", r.high],
      ["Equilibrium", r.equilibrium],
      ["Range low", r.low],
    ]);
    expect(planOverlay({ ...o, dealing_range: null }, o.times, only("range")).levels).toEqual([]);
  });

  it("draw the four previous day and week levels, and skip any the backend did not send", () => {
    const o = overlay();
    const l = o.levels!;
    expect(planOverlay(o, o.times, only("levels")).levels.map((x) => [x.title, x.price])).toEqual([
      ["Previous day high", l.previous_day_high],
      ["Previous day low", l.previous_day_low],
      ["Previous week high", l.previous_week_high],
      ["Previous week low", l.previous_week_low],
    ]);
    const partial = planOverlay({ ...o, levels: { ...l, previous_week_high: null, previous_week_low: null } }, o.times, only("levels"));
    expect(partial.levels.map((x) => x.title)).toEqual(["Previous day high", "Previous day low"]);
    expect(planOverlay({ ...o, levels: null }, o.times, only("levels")).levels).toEqual([]);
  });

  it("say how old the previous day's candle is when it is older than an ordinary trading week allows", () => {
    const o = overlay();
    const titles = (daysBack: number | null) =>
      planOverlay({ ...o, levels: { ...o.levels!, days_back: daysBack } }, o.times, only("levels")).levels.map((x) => x.title);
    // 1 on a weekday, 3 on a Monday, up to 4 around a holiday: nothing to say
    for (const days of [1, 3, NORMAL_DAYS_BACK, null]) {
      expect(titles(days), String(days)).toEqual(["Previous day high", "Previous day low", "Previous week high", "Previous week low"]);
    }
    // more than that: the day lines say so, and are still drawn at the backend's prices
    expect(titles(NORMAL_DAYS_BACK + 1)).toEqual(["Previous day high (5 days old)", "Previous day low (5 days old)", "Previous week high", "Previous week low"]);
    expect(titles(612)[0]).toBe("Previous day high (612 days old)");
    const old = planOverlay({ ...o, levels: { ...o.levels!, days_back: 612 } }, o.times, only("levels")).levels;
    expect(old.map((x) => x.price)).toEqual([o.levels!.previous_day_high, o.levels!.previous_day_low, o.levels!.previous_week_high, o.levels!.previous_week_low]);
  });

  it("know when the levels are old", () => {
    const l = overlay().levels!;
    expect(NORMAL_DAYS_BACK).toBe(4);
    expect(levelsAreOld(null)).toBe(false);
    expect(levelsAreOld({ ...l, days_back: null })).toBe(false);
    expect(levelsAreOld({ ...l, days_back: 1 })).toBe(false);
    expect(levelsAreOld({ ...l, days_back: 4 })).toBe(false);
    expect(levelsAreOld({ ...l, days_back: 5 })).toBe(true);
    expect(levelsAreOld({ ...l, days_back: 612 })).toBe(true);
  });
});

describe("what is drawn is what the backend sent", () => {
  it("uses no price that is not in the reply, and keeps the markers in time order", () => {
    const o = overlay();
    const sent = new Set<number>([
      ...o.ema.flatMap((e) => e.values.filter((v): v is number => v !== null)),
      ...o.swings.map((s) => s.price),
      ...o.breaks.map((b) => b.level),
      ...o.sweeps.map((s) => s.level),
      o.dealing_range!.high,
      o.dealing_range!.low,
      o.dealing_range!.equilibrium,
      ...o.equal_levels.map((e) => e.level),
      o.levels!.previous_day_high!,
      o.levels!.previous_day_low!,
      o.levels!.previous_week_high!,
      o.levels!.previous_week_low!,
    ]);
    const draw = planOverlay(o, o.times, ALL);
    const drawn = [...draw.lines.flatMap((l) => l.points.map((p) => p.value)), ...draw.levels.map((l) => l.price)];
    expect(drawn.length).toBeGreaterThan(300);
    expect(drawn.filter((v) => !sent.has(v))).toEqual([]);
    for (let i = 1; i < draw.markers.length; i++) expect(draw.markers[i]!.time).toBeGreaterThanOrEqual(draw.markers[i - 1]!.time);
    expect(new Set(draw.markers.map((m) => m.id)).size).toBe(draw.markers.length);
    expect(new Set(draw.lines.map((l) => l.id)).size).toBe(draw.lines.length);
    expect(new Set(draw.levels.map((l) => l.id)).size).toBe(draw.levels.length);
  });
});

describe("an analysis that lags the chart", () => {
  it("counts the candles on the chart that are newer than the newest one analysed", () => {
    const o = overlay();
    const newer = [...o.times, o.times[149]! + 900, o.times[149]! + 1800];
    expect(candlesBehind(o, o.times)).toBe(0);
    expect(candlesBehind(o, newer)).toBe(2);
    expect(candlesBehind(o, o.times.slice(0, 100))).toBe(0);
  });
});
