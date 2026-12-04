// TEST DOUBLE. The chart library draws on a canvas, which jsdom does not have, so page tests swap the
// chart for a marker that reports what it was given. The real chart is exercised in a real browser by
// scripts/smoke_dashboard.py.
import type { ChartProps } from "../src/components/Chart";

export function ChartStub({ bars, label, bid, resetKey, digits }: ChartProps) {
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
    />
  );
}
