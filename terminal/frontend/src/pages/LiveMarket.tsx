import { useMemo, useState } from "react";
import { api } from "../api/endpoints";
import { TIMEFRAMES, type Timeframe } from "../api/types";
import { Chart } from "../components/Chart";
import { NoData, Pill, Row, Tile, Unavailable } from "../components/parts";
import { PriceReadout } from "../components/PriceReadout";
import { toChartBar } from "../lib/bars";
import { fmtLocalDateTime, fmtOffset, fmtPrice, viewerTimeZone } from "../lib/format";
import { useLive } from "../state/Live";
import { usePoller } from "../state/poller";
import { useAdminToken } from "../state/Token";

const OVERLAYS: { what: string; stage: number; needs: string }[] = [
  { what: "Indicators", stage: 5, needs: "the technical analysis engine" },
  { what: "Support and resistance", stage: 5, needs: "the technical analysis engine" },
  { what: "Market structure", stage: 5, needs: "the technical analysis engine" },
  { what: "Liquidity zones", stage: 5, needs: "the technical analysis engine" },
  { what: "Entry and exit markers", stage: 10, needs: "the execution service" },
  { what: "Stop-loss and take-profit lines", stage: 10, needs: "the execution service" },
];

export function LiveMarket() {
  const { tick, status } = useLive();
  const { token } = useAdminToken();
  const [timeframe, setTimeframe] = useState<Timeframe>("M1");
  const candles = usePoller((signal) => api.candles(timeframe, 600, signal), 5000, { key: timeframe, keepData: true });
  const symbol = usePoller(api.symbol, 60000);
  const [sync, setSync] = useState<{ busy: boolean; message: string | null; failed: boolean }>({ busy: false, message: null, failed: false });

  const set = candles.data && candles.data.timeframe === timeframe ? candles.data : null;
  const bars = useMemo(() => (set ? set.bars.map(toChartBar) : []), [set]);
  const digits = symbol.data?.digits ?? null;
  const name = status.data?.symbol ?? symbol.data?.symbol ?? "Gold";
  const last = set?.bars[set.bars.length - 1];
  const offset = status.data?.server_time ?? null;

  const fetchHistory = async () => {
    setSync({ busy: true, message: null, failed: false });
    try {
      const result = await api.syncCandles(token, timeframe, 1000);
      setSync({ busy: false, failed: false, message: `Stored ${result.stored_new} new ${result.timeframe} candles (${result.received} received).` });
      candles.refresh();
    } catch (caught) {
      setSync({ busy: false, failed: true, message: caught instanceof Error ? caught.message : String(caught) });
    }
  };

  const overlay = !set
    ? candles.error
      ? candles.error.message
      : `Loading ${timeframe} candles.`
    : bars.length === 0
      ? `No ${timeframe} candles are stored yet. The backend stores a candle only after it has measured the broker's clock from live ticks and only once the candle has closed. If ticks are arriving, they will appear within about a minute.`
      : null;

  return (
    <div className="grid h-full min-h-[30rem] grid-cols-[minmax(0,1fr)_20rem] gap-px bg-line max-lg:h-auto max-lg:grid-cols-1">
      <section className="flex min-h-0 flex-col bg-panel" aria-label="Chart">
        <header className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2.5">
          <h1 className="text-[15px] font-semibold">{name}</h1>
          <div role="group" aria-label="Timeframe" className="flex gap-1">
            {TIMEFRAMES.map((tf) => (
              <button
                key={tf}
                type="button"
                aria-pressed={tf === timeframe}
                onClick={() => setTimeframe(tf)}
                className={`cursor-pointer border px-2.5 py-1 ${
                  tf === timeframe ? "border-brass text-brass" : "border-line text-mute hover:text-text"
                }`}
              >
                {tf}
              </button>
            ))}
          </div>
          <span className="text-mute">Times in {viewerTimeZone()}. Closed candles only.</span>
        </header>
        <div className="relative min-h-[24rem] flex-1">
          <Chart
            bars={bars}
            resetKey={timeframe}
            digits={digits}
            bid={tick.data ? { price: tick.data.bid, live: tick.data.usable } : null}
            label={`${name} ${timeframe} candlestick chart, ${bars.length} candles${last ? `, latest close ${fmtPrice(last.close, digits)}` : ""}`}
          />
          {overlay ? (
            <div className="absolute inset-0 grid place-items-center p-8 text-center text-mute" role={candles.error && !set ? "alert" : "status"}>
              <p className="max-w-md">{overlay}</p>
            </div>
          ) : null}
        </div>
        <footer className="px-4 py-2 text-mute">
          {set ? (
            <>
              {set.count} {set.timeframe} candles stored.
              {last ? ` Newest closed candle opened ${fmtLocalDateTime(last.time)}.` : ""}
              {set.assumed_offset_bars > 0
                ? ` ${set.assumed_offset_bars} older candles are drawn hollow: they pre-date the first live measurement of the broker's clock, so their times assume the clock has not changed since.`
                : ""}
              {candles.error ? ` The latest refresh failed: ${candles.error.message}` : ""}
            </>
          ) : (
            "No candles loaded."
          )}
        </footer>
      </section>

      <aside className="min-h-0 space-y-px overflow-y-auto bg-line max-lg:overflow-visible">
        <Tile title="Price">
          <PriceReadout tick={tick} known={status.data?.last_known_tick ?? null} digits={digits} />
        </Tile>
        <Tile title="Broker clock">
          {offset && offset.offset_seconds !== null ? (
            <p>
              <Pill tone={offset.confirmed_recently ? "ok" : "warn"}>{fmtOffset(offset.offset_seconds)}</Pill>
              <span className="mt-1 block text-mute">
                {offset.source === "observed" ? "Measured from live ticks" : offset.source === "assumed" ? "Assumed, not measured" : offset.source}
                {offset.confirmed_recently ? ", confirmed recently." : ", not confirmed recently."}
              </span>
            </p>
          ) : (
            <p className="text-mute">Not measured yet. Candle times cannot be corrected to UTC until live ticks arrive.</p>
          )}
        </Tile>
        <Tile title="Symbol">
          {symbol.data ? (
            <dl>
              <Row label="Digits">{symbol.data.digits ?? "Not reported"}</Row>
              <Row label="Contract size">{symbol.data.trade_contract_size ?? "Not reported"}</Row>
              <Row label="Minimum volume">{symbol.data.volume_min ?? "Not reported"}</Row>
              <Row label="Volume step">{symbol.data.volume_step ?? "Not reported"}</Row>
              <Row label="Tick size">{symbol.data.trade_tick_size ?? "Not reported"}</Row>
              <Row label="Tick value">{symbol.data.trade_tick_value ?? "Not reported"}</Row>
              <Row label="Stops level">{symbol.data.trade_stops_level ?? "Not reported"}</Row>
            </dl>
          ) : (
            <NoData error={symbol.error} what="the symbol specification" />
          )}
        </Tile>
        <Tile title="History">
          <p className="text-mute">The backend keeps candles up to date by itself. Fetch the latest 1000 {timeframe} candles now:</p>
          <button
            type="button"
            onClick={fetchHistory}
            disabled={token === "" || sync.busy}
            className="mt-2 cursor-pointer border border-line px-3 py-1.5 hover:border-brass disabled:cursor-not-allowed disabled:opacity-50"
          >
            {sync.busy ? "Fetching" : `Fetch ${timeframe} history`}
          </button>
          {token === "" ? <p className="mt-2 text-mute">Needs the admin token (Settings).</p> : null}
          {sync.message ? (
            <p role={sync.failed ? "alert" : "status"} className={`mt-2 ${sync.failed ? "text-down" : "text-mute"}`}>
              {sync.message}
            </p>
          ) : null}
        </Tile>
        <Tile title="Not on the chart yet">
          <div className="space-y-2">
            {OVERLAYS.map((o) => (
              <Unavailable key={o.what} what={o.what} stage={o.stage} needs={o.needs} />
            ))}
          </div>
        </Tile>
      </aside>
    </div>
  );
}
