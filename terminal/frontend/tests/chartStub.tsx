// TEST DOUBLE. The chart library draws on a canvas, which jsdom does not have, so page tests swap the
// chart for a marker that reports what it was given. The real chart is exercised in a real browser by
// scripts/smoke_dashboard.py.
import type { ChartProps } from "../src/components/Chart";

export function ChartStub({ bars, label, bid, resetKey, digits, overlay = null }: ChartProps) {
  // What the chart was asked to draw on top of the candles, in a form tests can read.
  const drawn = overlay && {
    lines: overlay.lines.map((l) => `${l.id}:${l.points.length}`),
    markers: overlay.markers.map((m) => `${m.text || "swing"}@${m.position}`),
    levels: overlay.levels.map((l) => `${l.title}=${l.price}`),
    offChart: overlay.offChart,
  };
  return (
    <div
      role="img"
      aria-label={label}
      data-testid="price-chart"
      data-bars={bars.length}
      data-hollow={bars.filter((b) => b.color !== undefined).length}
      data-bid={bid ? `${bid.price}:${bid.live ? "live" : "not-live"}` : "none"}
      data-reset-key={resetKey}
      data-digits={digits ?? "none"}
      data-overlay={drawn ? JSON.stringify(drawn) : "none"}
    />
  );
}
