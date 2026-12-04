import type { Bar } from "../api/types";

export const BAR_COLORS = { up: "#35b89c", down: "#e2645d" } as const;

export interface ChartBar {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  color?: string;
  wickColor?: string;
  borderColor?: string;
}

/**
 * Candles whose time was converted with an assumed broker-clock offset are drawn hollow, so they
 * cannot be mistaken for candles whose offset was observed.
 */
export function toChartBar(b: Bar): ChartBar {
  const base = { time: b.time, open: b.open, high: b.high, low: b.low, close: b.close };
  if (b.offset_basis !== "assumed") return base;
  const edge = b.close >= b.open ? BAR_COLORS.up : BAR_COLORS.down;
  return { ...base, color: "rgba(0,0,0,0)", borderColor: edge, wickColor: edge };
}

export type Plan = { kind: "none" } | { kind: "reset" } | { kind: "update"; bars: ChartBar[] };

const same = (a: ChartBar, b: ChartBar): boolean =>
  a.time === b.time &&
  a.open === b.open &&
  a.high === b.high &&
  a.low === b.low &&
  a.close === b.close &&
  a.color === b.color;

/**
 * Decides how to bring the chart from `prev` to `next` without redrawing everything. Stored candles
 * never change, so normally only newer candles are appended. Anything else redraws from scratch.
 */
export function planUpdate(prev: ChartBar[], next: ChartBar[]): Plan {
  if (next.length === 0) return prev.length === 0 ? { kind: "none" } : { kind: "reset" };
  if (prev.length === 0) return { kind: "reset" };
  const last = prev[prev.length - 1] as ChartBar;
  const first = prev[0] as ChartBar;
  if ((next[0] as ChartBar).time < first.time) return { kind: "reset" };
  const at = next.findIndex((b) => b.time === last.time);
  if (at === -1) return { kind: "reset" };
  const changed = next.slice(at).filter((b, i) => i > 0 || !same(b, last));
  return changed.length > 0 ? { kind: "update", bars: changed } : { kind: "none" };
}
