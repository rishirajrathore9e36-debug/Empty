import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";
import { BAR_COLORS, planUpdate, type ChartBar } from "../lib/bars";
import { decimalsOf, fmtLocalDateTime, fmtTickMark } from "../lib/format";

const toData = (b: ChartBar) => ({ ...b, time: b.time as UTCTimestamp });

export interface ChartProps {
  bars: ChartBar[];
  /** A new key (for example another timeframe) redraws the chart from scratch. */
  resetKey: string;
  digits: number | null;
  /** The live bid as a dashed line. `live: false` draws it grey and labels it. Null draws nothing. */
  bid: { price: number; live: boolean } | null;
  label: string;
}

export function Chart({ bars, resetKey, digits, bid, label }: ChartProps) {
  const host = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const lineRef = useRef<IPriceLine | null>(null);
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
