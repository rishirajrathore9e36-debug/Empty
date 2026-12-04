import type { KnownTick, Tick } from "../api/types";
import { fmtAge, fmtPrice } from "../lib/format";
import { freshnessTone, freshnessWord, priceOpacity } from "../lib/status";
import type { Polled } from "../state/poller";
import { NoData, Pill } from "./parts";

function Figure({ label, value, big, opacity }: { label: string; value: string; big?: boolean; opacity: number }) {
  return (
    <div>
      <div className="text-mute">{label}</div>
      <div
        className={`tabular-nums ${big ? "text-[2.5rem] leading-none font-medium text-text" : "text-[1.25rem] text-text"}`}
        style={{ opacity }}
      >
        {value}
      </div>
    </div>
  );
}

/**
 * The live price. The numerals fade as the tick ages (the server decides fresh, delayed or stale), and
 * when there is no tick at all the price is replaced by the reason, never by an old number.
 */
export function PriceReadout({
  tick,
  known,
  digits,
}: {
  tick: Polled<Tick>;
  known: KnownTick | null;
  digits: number | null;
}) {
  const t = tick.data;
  if (!t) {
    return (
      <div>
        <div className="text-[1.25rem] text-text">No live price</div>
        <div className="mt-1">
          <NoData error={tick.error} what="the price" />
        </div>
        {known ? (
          <p className="mt-2 text-mute">
            Last known: bid {fmtPrice(known.bid, digits)}, ask {fmtPrice(known.ask, digits)}, {fmtAge(known.age_seconds)} old.
          </p>
        ) : null}
      </div>
    );
  }
  const opacity = priceOpacity(t.freshness);
  const word = freshnessWord[t.freshness];
  return (
    <div>
      <div className="flex flex-wrap items-end gap-x-8 gap-y-3">
        <Figure label="Bid" value={fmtPrice(t.bid, digits)} big opacity={opacity} />
        <Figure label="Ask" value={fmtPrice(t.ask, digits)} opacity={opacity} />
        <Figure label="Spread" value={fmtPrice(t.spread, digits)} opacity={opacity} />
      </div>
      <div className="mt-3">
        <Pill tone={freshnessTone(t.freshness)}>
          {t.freshness === "unknown" || t.age_seconds === null ? word : `${word}, ${fmtAge(t.age_seconds)} old`}
        </Pill>
      </div>
    </div>
  );
}
