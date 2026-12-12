// Turns what the backend measured (GET /api/analysis/{timeframe}/overlay) into things the chart can draw. Nothing
// here is analysis. The prices, times and values are the backend's, drawn as they came. This file only decides
// which of them are on the candles that are on screen, and how each kind is styled.
import type { Overlay, PriorLevels } from "../api/analysisTypes";

/**
 * How many stored candles the chart and every analysis request read. They all read the same number, so the
 * analysis covers the same stretch of time as the chart, and an EMA is the same number on every page.
 */
export const ANALYSIS_CANDLES = 600;

/**
 * The most broker days that can separate the previous daily candle from the analysed candle in an ordinary trading
 * week: 1 on most weekdays, 3 on a Monday, 4 around a holiday. A larger gap means the daily candles have stopped
 * arriving, so what the backend calls the previous day is old, and the dashboard says so.
 */
export const NORMAL_DAYS_BACK = 4;

/** True when the previous day levels come from a daily candle that is older than an ordinary trading week allows. */
export const levelsAreOld = (levels: PriorLevels | null): levels is PriorLevels & { days_back: number } =>
  levels !== null && levels.days_back !== null && levels.days_back > NORMAL_DAYS_BACK;

export const OVERLAY_KINDS = ["ema", "swings", "breaks", "liquidity", "range", "levels"] as const;
export type OverlayKind = (typeof OVERLAY_KINDS)[number];
export type OverlayChoice = Record<OverlayKind, boolean>;

export const NOTHING_CHOSEN: OverlayChoice = { ema: false, swings: false, breaks: false, liquidity: false, range: false, levels: false };
export const anyChosen = (choice: OverlayChoice): boolean => OVERLAY_KINDS.some((kind) => choice[kind]);

export const OVERLAY_LABELS: Record<OverlayKind, string> = {
  ema: "Moving averages (EMA)",
  swings: "Swing highs and lows",
  breaks: "Structure breaks (BOS, CHoCH)",
  liquidity: "Liquidity sweeps and equal highs and lows",
  range: "Dealing range",
  levels: "Previous day and week high and low",
};

const COLORS = {
  up: "#35b89c",
  down: "#e2645d",
  swing: "#8392a3",
  liquidity: "#e0a458",
  range: "#5a6878",
  equilibrium: "#8392a3",
  day: "#c9a96e",
  week: "#7d8fa3",
} as const;

const EMA_COLORS = ["#6cb6ff", "#b392f0", "#f0a3c0", "#9aa9ba", "#e8edf2"] as const;
const EMA_WIDTHS = [1, 1, 2, 2, 3] as const;

/** How the EMA at position `index` (shortest period first) is drawn. The legend uses the same. */
export function emaStyle(index: number): { color: string; width: 1 | 2 | 3 } {
  return { color: EMA_COLORS[index % EMA_COLORS.length] as string, width: EMA_WIDTHS[index % EMA_WIDTHS.length] as 1 | 2 | 3 };
}

export interface LineDraw {
  id: string;
  color: string;
  width: 1 | 2 | 3;
  dashed: boolean;
  /** Strictly increasing in time, and every time is the opening time of a candle on the chart. */
  points: { time: number; value: number }[];
}

export interface MarkerDraw {
  id: string;
  time: number;
  position: "aboveBar" | "belowBar";
  shape: "circle" | "square";
  color: string;
  text: string;
  size: number;
}

export interface LevelDraw {
  id: string;
  title: string;
  price: number;
  color: string;
  style: "solid" | "dotted" | "dashed";
}

export interface OverlayDraw {
  lines: LineDraw[];
  markers: MarkerDraw[];
  levels: LevelDraw[];
  /** Swings, breaks and sweeps that were not drawn because their candle is not among the candles on the chart. */
  offChart: number;
}

/** The first of the ascending `times` that is `t` or later, or null when all are earlier. */
function firstAtOrAfter(times: readonly number[], t: number): number | null {
  let low = 0;
  let high = times.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if ((times[middle] as number) < t) low = middle + 1;
    else high = middle;
  }
  return low < times.length ? (times[low] as number) : null;
}

/**
 * What to draw for the chosen kinds. `shown` is the opening time of every candle on the chart, oldest first.
 * A mark is drawn only on a candle that is on the chart, so a line or marker can never sit between candles or
 * stretch the time axis.
 */
export function planOverlay(data: Overlay, shown: readonly number[], choice: OverlayChoice): OverlayDraw {
  const draw: OverlayDraw = { lines: [], markers: [], levels: [], offChart: 0 };
  if (shown.length === 0) return draw;
  const onChart = new Set(shown);

  if (choice.ema) {
    data.ema.forEach(({ period, values }, index) => {
      const points: { time: number; value: number }[] = [];
      data.times.forEach((time, at) => {
        const value = values[at];
        if (value !== null && value !== undefined && onChart.has(time)) points.push({ time, value });
      });
      if (points.length > 0) draw.lines.push({ id: `ema-${period}`, ...emaStyle(index), dashed: false, points });
    });
  }

  if (choice.swings) {
    for (const swing of data.swings) {
      if (!onChart.has(swing.time)) {
        draw.offChart += 1;
        continue;
      }
      draw.markers.push({
        id: `swing-${swing.kind}-${swing.time}`,
        time: swing.time,
        position: swing.kind === "high" ? "aboveBar" : "belowBar",
        shape: "circle",
        color: COLORS.swing,
        text: "",
        size: 0.5,
      });
    }
  }

  if (choice.breaks) {
    for (const brk of data.breaks) {
      if (!onChart.has(brk.time)) {
        draw.offChart += 1;
        continue;
      }
      const up = brk.direction === "up";
      const color = up ? COLORS.up : COLORS.down;
      const id = `break-${brk.direction}-${brk.time}`;
      draw.markers.push({ id, time: brk.time, position: up ? "aboveBar" : "belowBar", shape: "square", color, text: brk.kind, size: 0.5 });
      // The line runs from the swing that was broken to the candle that broke it, at the level that was broken.
      const from = firstAtOrAfter(shown, brk.swing_time);
      if (from !== null && from < brk.time) {
        draw.lines.push({ id, color, width: 1, dashed: true, points: [{ time: from, value: brk.level }, { time: brk.time, value: brk.level }] });
      }
    }
  }

  if (choice.liquidity) {
    for (const sweep of data.sweeps) {
      if (!onChart.has(sweep.time)) {
        draw.offChart += 1;
        continue;
      }
      draw.markers.push({
        id: `sweep-${sweep.side}-${sweep.time}`,
        time: sweep.time,
        position: sweep.side === "high" ? "aboveBar" : "belowBar",
        shape: "circle",
        color: COLORS.liquidity,
        text: sweep.of_equal_level ? "Equal sweep" : "Sweep",
        size: 0.6,
      });
    }
    data.equal_levels.forEach((equal, at) => {
      draw.levels.push({
        id: `equal-${equal.side}-${at}`,
        title: equal.side === "high" ? "Equal highs" : "Equal lows",
        price: equal.level,
        color: COLORS.liquidity,
        style: "dotted",
      });
    });
  }

  if (choice.range && data.dealing_range) {
    const r = data.dealing_range;
    draw.levels.push(
      { id: "range-high", title: "Range high", price: r.high, color: COLORS.range, style: "dotted" },
      { id: "range-equilibrium", title: "Equilibrium", price: r.equilibrium, color: COLORS.equilibrium, style: "dashed" },
      { id: "range-low", title: "Range low", price: r.low, color: COLORS.range, style: "dotted" },
    );
  }

  if (choice.levels && data.levels) {
    const l = data.levels;
    const add = (id: string, title: string, price: number | null, color: string, style: LevelDraw["style"]) => {
      if (price !== null) draw.levels.push({ id, title, price, color, style });
    };
    // an old daily candle is still drawn, but its title says how old it is
    const age = levelsAreOld(l) ? ` (${l.days_back} days old)` : "";
    add("previous-day-high", `Previous day high${age}`, l.previous_day_high, COLORS.day, "solid");
    add("previous-day-low", `Previous day low${age}`, l.previous_day_low, COLORS.day, "solid");
    add("previous-week-high", "Previous week high", l.previous_week_high, COLORS.week, "dashed");
    add("previous-week-low", "Previous week low", l.previous_week_low, COLORS.week, "dashed");
  }

  draw.markers.sort((a, b) => a.time - b.time);
  return draw;
}

/** The latest value of every EMA the backend sent, with the colour it is drawn in. Null while it cannot be computed. */
export function emaLegend(data: Overlay): { period: number; color: string; latest: number | null }[] {
  return data.ema.map(({ period, values }, index) => ({ period, color: emaStyle(index).color, latest: values[values.length - 1] ?? null }));
}

/** How many candles on the chart are newer than the newest candle the analysis covers. */
export function candlesBehind(data: Overlay, shown: readonly number[]): number {
  const newest = data.times[data.times.length - 1];
  return newest === undefined ? shown.length : shown.filter((time) => time > newest).length;
}
