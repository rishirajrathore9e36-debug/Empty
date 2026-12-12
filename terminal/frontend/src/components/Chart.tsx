import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";
import { BAR_COLORS, planUpdate, type ChartBar } from "../lib/bars";
import { decimalsOf, fmtLocalDateTime, fmtTickMark } from "../lib/format";
import type { LevelDraw, LineDraw, MarkerDraw, OverlayDraw } from "../lib/overlay";

const toData = (b: ChartBar) => ({ ...b, time: b.time as UTCTimestamp });

const LEVEL_STYLES = { solid: LineStyle.Solid, dotted: LineStyle.Dotted, dashed: LineStyle.Dashed } as const;

const toMarker = (m: MarkerDraw): SeriesMarker<Time> => ({
  id: m.id,
  time: m.time as UTCTimestamp,
  position: m.position,
  shape: m.shape,
  color: m.color,
  text: m.text,
  size: m.size,
});

/** Brings the line series on the chart to exactly `lines`: new ones are added, changed ones redrawn, others removed. */
function syncLines(chart: IChartApi, drawn: Map<string, ISeriesApi<"Line">>, lines: LineDraw[]): void {
  const wanted = new Set(lines.map((line) => line.id));
  for (const [id, series] of drawn) {
    if (!wanted.has(id)) {
      chart.removeSeries(series);
      drawn.delete(id);
    }
  }
  for (const line of lines) {
    let series = drawn.get(line.id);
    if (!series) {
      series = chart.addSeries(LineSeries, { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      drawn.set(line.id, series);
    }
    series.applyOptions({ color: line.color, lineWidth: line.width, lineStyle: line.dashed ? LineStyle.Dashed : LineStyle.Solid });
    series.setData(line.points.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
  }
}

/** Brings the horizontal price levels on the chart to exactly `levels`. */
function syncLevels(series: ISeriesApi<"Candlestick">, drawn: Map<string, IPriceLine>, levels: LevelDraw[]): void {
  const wanted = new Set(levels.map((level) => level.id));
  for (const [id, line] of drawn) {
    if (!wanted.has(id)) {
      series.removePriceLine(line);
      drawn.delete(id);
    }
  }
  for (const level of levels) {
    const options = {
      price: level.price,
      color: level.color,
      lineWidth: 1 as const,
      lineStyle: LEVEL_STYLES[level.style],
      axisLabelVisible: true,
      title: level.title,
    };
    const existing = drawn.get(level.id);
    if (existing) existing.applyOptions(options);
    else drawn.set(level.id, series.createPriceLine(options));
  }
}

export interface ChartProps {
  bars: ChartBar[];
  /** A new key (for example another timeframe) redraws the chart from scratch. */
  resetKey: string;
  digits: number | null;
  /** The live bid as a dashed line. `live: false` draws it grey and labels it. Null draws nothing. */
  bid: { price: number; live: boolean } | null;
  label: string;
  /** What the technical analysis adds on top of the candles (see lib/overlay.ts). Null or absent draws nothing extra. */
  overlay?: OverlayDraw | null;
}

export function Chart({ bars, resetKey, digits, bid, label, overlay = null }: ChartProps) {
  const host = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const lineRef = useRef<IPriceLine | null>(null);
  const linesRef = useRef(new Map<string, ISeriesApi<"Line">>());
  const levelsRef = useRef(new Map<string, IPriceLine>());
  const markersRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const shown = useRef<{ key: string; bars: ChartBar[] }>({ key: "", bars: [] });

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: "#8392a3",
        fontSize: 12,
        // Required by the library's licence: the logo links to TradingView. Do not turn it off (see NOTICE.md).
        attributionLogo: true,
      },
      grid: { vertLines: { color: "#1a232e" }, horzLines: { color: "#1a232e" } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: "#263240" },
      timeScale: {
        borderColor: "#263240",
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (t: Time) => fmtTickMark(Number(t)),
      },
      localization: { timeFormatter: (t: Time) => fmtLocalDateTime(Number(t)) },
    });
    const series = chart.addSeries(CandlestickSeries, {
      upColor: BAR_COLORS.up,
      downColor: BAR_COLORS.down,
      borderUpColor: BAR_COLORS.up,
      borderDownColor: BAR_COLORS.down,
      wickUpColor: BAR_COLORS.up,
      wickDownColor: BAR_COLORS.down,
      borderVisible: true,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    chartRef.current = chart;
    seriesRef.current = series;
    shown.current = { key: "", bars: [] };
    return () => {
      chart.remove();
      chartRef.current = seriesRef.current = null;
      lineRef.current = null;
      linesRef.current.clear();
      levelsRef.current.clear();
      markersRef.current = null;
    };
  }, []);

  const precision = digits ?? Math.max(0, ...bars.slice(-50).map((b) => decimalsOf(b.close)));
  useEffect(() => {
    seriesRef.current?.applyOptions({ priceFormat: { type: "price", precision, minMove: 10 ** -precision } });
  }, [precision]);

  useEffect(() => {
    const series = seriesRef.current;
    const chart = chartRef.current;
    if (!series || !chart) return;
    const plan = shown.current.key !== resetKey ? ({ kind: "reset" } as const) : planUpdate(shown.current.bars, bars);
    if (plan.kind === "reset") {
      series.setData(bars.map(toData));
      if (bars.length > 0) {
        chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, bars.length - 120), to: bars.length + 4 });
      }
    } else if (plan.kind === "update") {
      for (const b of plan.bars) series.update(toData(b));
    }
    shown.current = { key: resetKey, bars };
  }, [bars, resetKey]);

  useEffect(() => {
    const series = seriesRef.current;
    const chart = chartRef.current;
    if (!series || !chart) return;
    syncLines(chart, linesRef.current, overlay?.lines ?? []);
    syncLevels(series, levelsRef.current, overlay?.levels ?? []);
    if (!markersRef.current) markersRef.current = createSeriesMarkers(series, []);
    markersRef.current.setMarkers((overlay?.markers ?? []).map(toMarker));
  }, [overlay]);

  const price = bid?.price;
  const live = bid?.live;
  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    if (price === undefined || live === undefined) {
      if (lineRef.current) series.removePriceLine(lineRef.current);
      lineRef.current = null;
      return;
    }
    const options = {
      price,
      color: live ? "#cdb27a" : "#5a6878",
      lineWidth: 1 as const,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: true,
      title: live ? "Bid" : "Bid, not live",
    };
    if (lineRef.current) lineRef.current.applyOptions(options);
    else lineRef.current = series.createPriceLine(options);
  }, [price, live]);

  return <div ref={host} role="img" aria-label={label} className="h-full w-full" data-testid="price-chart" />;
}
