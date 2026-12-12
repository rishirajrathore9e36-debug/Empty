import { useMemo, useState } from "react";
import type { OverlayReply } from "../api/analysisTypes";
import { api } from "../api/endpoints";
import type { ApiError } from "../api/http";
import type { Timeframe } from "../api/types";
import { Chart } from "../components/Chart";
import { NoData, Pill, Row, Tile, Unavailable } from "../components/parts";
import { PriceReadout } from "../components/PriceReadout";
import { TimeframePicker } from "../components/TimeframePicker";
import { toChartBar } from "../lib/bars";
import { fmtLocalDateTime, fmtOffset, fmtPrice, viewerTimeZone } from "../lib/format";
import {
  ANALYSIS_CANDLES,
  NOTHING_CHOSEN,
  OVERLAY_KINDS,
  OVERLAY_LABELS,
  anyChosen,
  candlesBehind,
  emaLegend,
  levelsAreOld,
  planOverlay,
  type OverlayChoice,
  type OverlayDraw,
  type OverlayKind,
} from "../lib/overlay";
import { useLive } from "../state/Live";
import { usePoller } from "../state/poller";
import { useAdminToken } from "../state/Token";

const STILL_TO_COME: { what: string; stage: number; needs: string }[] = [
  { what: "Entry and exit markers", stage: 10, needs: "the execution service" },
  { what: "Stop-loss and take-profit lines", stage: 10, needs: "the execution service" },
];

const MEANINGS: [string, string][] = [
  ["Swing high or low", "A candle whose high (or low) is beyond the candles on either side of it. It only becomes known a few candles later, so the newest ones appear after the fact."],
  ["BOS and CHoCH", "A candle closes beyond the last swing high or low. A break with the trend is a BOS, a break against it is a CHoCH. The dashed line runs from that swing to the candle that broke it."],
  ["Sweep", "A wick beyond an earlier swing that closes back inside it. An equal sweep took out swings that sit at almost the same price."],
  ["Equal highs and lows", "Two swing highs (or lows) at almost the same price."],
  ["Dealing range", "From the last confirmed swing low to the last confirmed swing high. Equilibrium is the middle of it."],
  ["Previous day and week", "The high and low of the broker's previous daily candle and of the previous week's daily candles."],
];

/** What the analysis tile says about the analysis that came back. */
function AnalysisStatus({
  choice,
  reply,
  error,
  draw,
  behind,
  digits,
  timeframe,
}: {
  choice: OverlayChoice;
  reply: OverlayReply | null;
  error: ApiError | null;
  draw: OverlayDraw | null;
  behind: number;
  digits: number | null;
  timeframe: Timeframe;
}) {
  if (!reply) return <NoData error={error} what="the analysis" />;
  const o = reply.overlay;
  if (!o) {
    return (
      <p role="status" className="text-mute">
        Nothing to draw. {reply.warnings.join(" ")}
      </p>
    );
  }
  const newest = o.times[o.times.length - 1] as number;
  return (
    <div className="space-y-2 text-mute">
      <p>
        Measured by the backend from {reply.bars_used} {timeframe} candles, the newest opened {fmtLocalDateTime(newest)}.
        {behind > 0 ? ` It is ${behind} ${behind === 1 ? "candle" : "candles"} behind the chart and catches up at the next refresh.` : ""}
      </p>
      {choice.ema ? (
        <ul aria-label="Moving averages" className="space-y-0.5">
          {emaLegend(o).map((e) => (
            <li key={e.period} className="flex items-center justify-between gap-3">
              <span className="flex items-center gap-2 text-text">
                <span aria-hidden="true" className="inline-block h-0.5 w-4" style={{ backgroundColor: e.color }} />
                EMA {e.period}
              </span>
              <span className="tabular-nums">{e.latest === null ? "needs more candles" : fmtPrice(e.latest, digits)}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {choice.range && !o.dealing_range ? <p>No dealing range yet. It needs a confirmed swing high above a confirmed swing low.</p> : null}
      {choice.levels && levelsAreOld(o.levels) ? (
        <p>
          The previous day levels come from a daily candle {o.levels.days_back} days before the newest analysed candle (normally 1 to 4), so they are out of
          date.
        </p>
      ) : null}
      {draw && draw.offChart > 0 ? (
        <p>
          {draw.offChart} {draw.offChart === 1 ? "mark is" : "marks are"} not drawn because {draw.offChart === 1 ? "its candle is" : "their candles are"} not on the chart.
        </p>
      ) : null}
      {reply.warnings.map((w) => (
        <p key={w}>{w}</p>
      ))}
    </div>
  );
}

export function LiveMarket() {
  const { tick, status } = useLive();
  const { token } = useAdminToken();
  const [timeframe, setTimeframe] = useState<Timeframe>("M1");
  const candles = usePoller((signal) => api.candles(timeframe, ANALYSIS_CANDLES, signal), 5000, { key: timeframe, keepData: true });
  const symbol = usePoller(api.symbol, 60000);
  const [sync, setSync] = useState<{ busy: boolean; message: string | null; failed: boolean }>({ busy: false, message: null, failed: false });

  const set = candles.data && candles.data.timeframe === timeframe ? candles.data : null;
  const bars = useMemo(() => (set ? set.bars.map(toChartBar) : []), [set]);
  const firstTime = bars[0]?.time;
  const newestTime = bars[bars.length - 1]?.time;
  // The candles on the chart only ever grow at the newest end, so these three say when the list of times changes.
  const shownTimes = useMemo(() => bars.map((b) => b.time), [bars.length, firstTime, newestTime]);

  // Nothing is requested, and nothing is drawn, until the person chooses something to draw.
  const [choice, setChoice] = useState<OverlayChoice>(NOTHING_CHOSEN);
  const toggle = (kind: OverlayKind) => setChoice((previous) => ({ ...previous, [kind]: !previous[kind] }));
  const analysis = usePoller((signal) => api.overlay(timeframe, ANALYSIS_CANDLES, signal), 10000, { key: timeframe, enabled: anyChosen(choice) });
  const reply = analysis.data && analysis.data.timeframe === timeframe ? analysis.data : null;
  const draw = useMemo(() => (reply?.overlay ? planOverlay(reply.overlay, shownTimes, choice) : null), [reply, shownTimes, choice]);
  const behind = reply?.overlay ? candlesBehind(reply.overlay, shownTimes) : 0;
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
          <TimeframePicker value={timeframe} onChange={setTimeframe} />
          <span className="text-mute">Times in {viewerTimeZone()}. Closed candles only.</span>
        </header>
        <div className="relative min-h-[24rem] flex-1">
          <Chart
            bars={bars}
            resetKey={timeframe}
            digits={digits}
            bid={tick.data ? { price: tick.data.bid, live: tick.data.usable } : null}
            overlay={draw}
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
        <Tile title="Analysis on the chart">
          <fieldset className="space-y-1.5">
            <legend className="sr-only">What to draw on the chart</legend>
            {OVERLAY_KINDS.map((kind) => (
              <label key={kind} className="flex cursor-pointer items-start gap-2">
                <input type="checkbox" checked={choice[kind]} onChange={() => toggle(kind)} className="mt-1 accent-[#cdb27a]" />
                <span>{OVERLAY_LABELS[kind]}</span>
              </label>
            ))}
          </fieldset>
          <div className="mt-3">
            {anyChosen(choice) ? (
              <AnalysisStatus choice={choice} reply={reply} error={analysis.error} draw={draw} behind={behind} digits={digits} timeframe={timeframe} />
            ) : (
              <p className="text-mute">Nothing is drawn until you choose it. What is drawn is measured by the backend from its stored, closed candles.</p>
            )}
          </div>
          <details className="mt-3 text-mute">
            <summary className="cursor-pointer text-text">What the marks mean</summary>
            <dl className="mt-2 space-y-1.5">
              {MEANINGS.map(([term, meaning]) => (
                <div key={term}>
                  <dt className="text-text">{term}</dt>
                  <dd>{meaning}</dd>
                </div>
              ))}
            </dl>
          </details>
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
        <Tile title="Not on the chart">
          <p className="text-mute">
            Fair value gaps, order blocks and the indicator readings (RSI, MACD, ATR, Bollinger Bands, Stochastic, ADX and VWAP) are listed on the{" "}
            <a href="#/analysis" className="text-brass underline">
              Analysis page
            </a>
            . They are not drawn here.
          </p>
          <div className="mt-3 space-y-2">
            {STILL_TO_COME.map((o) => (
              <Unavailable key={o.what} what={o.what} stage={o.stage} needs={o.needs} />
            ))}
          </div>
        </Tile>
      </aside>
    </div>
  );
}
