import { useState, type ReactNode } from "react";
import type { Bias, MtfReply, MtfTimeframe, Setup, Snapshot } from "../api/analysisTypes";
import { api } from "../api/endpoints";
import type { ApiError } from "../api/http";
import type { Timeframe } from "../api/types";
import { NoData, Row, Tile } from "../components/parts";
import { TimeframePicker } from "../components/TimeframePicker";
import { fmtBarsAgo, fmtDaysBefore, fmtLocalDateTime, fmtPrice, fmtScore, fmtShare, viewerTimeZone } from "../lib/format";
import { ANALYSIS_CANDLES, levelsAreOld } from "../lib/overlay";
import { words } from "../lib/status";
import { usePoller } from "../state/poller";

const NOT_YET = "Not enough candles yet";

const BIAS_LOOK: Record<Bias, { glyph: string; color: string; word: string }> = {
  bullish: { glyph: "▲", color: "text-up", word: "bullish" },
  bearish: { glyph: "▼", color: "text-down", word: "bearish" },
  neutral: { glyph: "●", color: "text-mute", word: "neutral" },
  insufficient_data: { glyph: "○", color: "text-mute", word: "not enough data" },
};

/** A bias with a glyph and a word, so it never depends on colour alone. */
function BiasLabel({ bias }: { bias: Bias }) {
  const look = BIAS_LOOK[bias];
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span aria-hidden="true" className={look.color}>
        {look.glyph}
      </span>
      <span>{look.word}</span>
    </span>
  );
}

const voteWord = (vote: number | null): string => (vote === null ? "no vote" : vote > 0 ? "up" : vote < 0 ? "down" : "neutral");

const PARAMETER_LABELS: Record<string, string> = {
  ema_periods: "EMA periods",
  rsi_period: "RSI period",
  macd: "MACD (fast, slow, signal)",
  atr_period: "ATR period",
  bollinger_period: "Bollinger period",
  bollinger_k: "Bollinger width (standard deviations)",
  stochastic: "Stochastic (K, smoothing, D)",
  adx_period: "ADX period",
  swing_strength: "Swing strength (candles on each side)",
  eq_tolerance_atr: "Equal level tolerance (in ATRs)",
  eq_lookback_bars: "Equal level look-back (candles)",
  fvg_min_atr: "Smallest fair value gap (in ATRs)",
  breakout_window: "Breakout window (candles)",
  breakout_fail_bars: "Breakout failure window (candles)",
  vol_mean_window: "Volatility averaging window (candles)",
  vol_expansion: "Expansion at or above (ATR ratio)",
  vol_contraction: "Contraction at or below (ATR ratio)",
  recent_bars: "Recent window (candles)",
  listed: "Most items listed",
};

function Sub({ children }: { children: ReactNode }) {
  return <h3 className="mb-1.5 text-[13px] font-semibold text-text">{children}</h3>;
}

function Notes({ items }: { items: string[] }) {
  return items.length === 0 ? null : (
    <ul className="space-y-0.5 text-mute">
      {items.map((w) => (
        <li key={w}>{w}</li>
      ))}
    </ul>
  );
}

// ---- all timeframes together -----------------------------------------------------------------

function memberText(members: Record<string, number>): string {
  const parts = Object.entries(members).map(([name, vote]) => `${words(name)} ${voteWord(vote)}`);
  return parts.length === 0 ? "no member could be read yet" : parts.join(", ");
}

function MtfRow({ t, digits }: { t: MtfTimeframe; digits: number | null }) {
  const head = (
    <th scope="row" className="py-1.5 pr-3 text-left font-normal">
      <div className="text-text">{t.timeframe}</div>
      <div className="text-mute">
        {t.role ?? "no role"}, weight {t.weight.toFixed(2)}
      </div>
    </th>
  );
  if (t.status !== "ok" || !t.families) {
    return (
      <tr className="border-t border-line/60 align-top">
        {head}
        <td colSpan={7} className="py-1.5 text-mute">
          Not enough data. {t.reason ?? ""} ({t.bars_used} {t.bars_used === 1 ? "candle" : "candles"} stored.)
        </td>
      </tr>
    );
  }
  const vote = (family: "trend" | "momentum" | "structure") => {
    const f = t.families?.[family];
    return (
      <td className="py-1.5 pr-3" title={f ? memberText(f.members) : undefined}>
        {voteWord(f?.vote ?? null)}
      </td>
    );
  };
  const strength = t.trend_strength;
  return (
    <tr className="border-t border-line/60 align-top">
      {head}
      <td className="py-1.5 pr-3">
        <BiasLabel bias={t.bias} />
        <div className="text-mute">score {t.score === null ? NOT_YET : fmtScore(t.score)}</div>
      </td>
      {vote("trend")}
      {vote("momentum")}
      {vote("structure")}
      <td className="py-1.5 pr-3">
        {strength && strength.adx !== null ? `ADX ${strength.adx.toFixed(1)}, ${strength.trending ? "trending" : "not trending"}` : NOT_YET}
      </td>
      <td className="py-1.5 pr-3">{t.volatility ?? NOT_YET}</td>
      <td className="py-1.5">
        {t.premium_discount ?? NOT_YET}
        {t.close !== null ? <div className="text-mute">close {fmtPrice(t.close, digits)}</div> : null}
      </td>
    </tr>
  );
}

function SetupView({ setup, digits }: { setup: Setup; digits: number | null }) {
  const { sweep } = setup;
  if (setup.status === "unavailable") {
    return <p className="text-mute">No {setup.timeframe} candles are stored, so there is no setup to look for.</p>;
  }
  if (!sweep) {
    return (
      <p className="text-mute">
        No liquidity sweep on {setup.timeframe} in the last {setup.lookback_bars} candles.
      </p>
    );
  }
  const c = setup.confirmation;
  return (
    <dl>
      <Row label="Direction">{setup.direction ?? "none"}</Row>
      <Row label={`Sweep on ${setup.timeframe}`}>
        {sweep.side === "low" ? "swing low" : "swing high"}
        {sweep.of_equal_level ? " (an equal level)" : ""} swept at {fmtPrice(sweep.level, digits)}, {fmtBarsAgo(sweep.bars_ago)}
      </Row>
      <Row label={`Confirmation on ${setup.confirm_timeframe}`}>
        {c ? `${c.kind} ${c.direction} at ${fmtPrice(c.level, digits)}, candle opened ${fmtLocalDateTime(c.time)}` : "Not yet"}
      </Row>
    </dl>
  );
}

function MtfView({ reply, error, digits }: { reply: MtfReply | null; error: ApiError | null; digits: number | null }) {
  if (!reply) return <NoData error={error} what="the multi-timeframe view" />;
  const { overall, parameters: p } = reply;
  return (
    <div className="space-y-5">
      <div>
        <dl>
          <Row label="Overall bias">
            <BiasLabel bias={overall.bias} />
          </Row>
          <Row label="Score">{overall.score === null ? "None" : fmtScore(overall.score)}</Row>
          <Row label="Agreement">{overall.agreement === null ? "Not applicable" : `${fmtShare(overall.agreement)} of the weight`}</Row>
          <Row label="Based on">{overall.timeframes_used.length === 0 ? "No timeframe" : overall.timeframes_used.join(", ")}</Row>
        </dl>
        <p className="mt-3 text-text">{reply.assessment.text}</p>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[44rem] text-left">
          <caption className="sr-only">Bias of each timeframe</caption>
          <thead className="text-mute">
            <tr>
              <th scope="col" className="pb-1 pr-3 text-left font-normal">
                Timeframe
              </th>
              <th scope="col" className="pb-1 pr-3 text-left font-normal">
                Bias
              </th>
              <th scope="col" className="pb-1 pr-3 text-left font-normal">
                Trend
              </th>
              <th scope="col" className="pb-1 pr-3 text-left font-normal">
                Momentum
              </th>
              <th scope="col" className="pb-1 pr-3 text-left font-normal">
                Structure
              </th>
              <th scope="col" className="pb-1 pr-3 text-left font-normal">
                Trend strength
              </th>
              <th scope="col" className="pb-1 pr-3 text-left font-normal">
                Volatility
              </th>
              <th scope="col" className="pb-1 text-left font-normal">
                Zone
              </th>
            </tr>
          </thead>
          <tbody>
            {reply.timeframes.map((t) => (
              <MtfRow key={t.timeframe} t={t} digits={digits} />
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-mute">
        A timeframe's bias is the average of up to three votes: trend (EMA stack and MACD), momentum (RSI and Stochastic) and structure (swings and breaks).
        It needs at least {p.min_families} votes, and is bullish at +{p.bias_threshold.toFixed(2)} or more and bearish at -{p.bias_threshold.toFixed(2)} or less. Hover a vote for
        the indicators behind it.
      </p>

      <div>
        <Sub>Timeframes in conflict</Sub>
        {reply.conflicts.length > 0 ? (
          <ul className="space-y-0.5">
            {reply.conflicts.map((c) => (
              <li key={`${c.higher}-${c.lower}`}>
                {c.higher} is {c.higher_bias} while {c.lower} is {c.lower_bias}.
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-mute">{reply.aligned ? "The timeframes that have a direction all agree." : "None. Fewer than two timeframes have a direction."}</p>
        )}
      </div>

      <div>
        <Sub>Setup</Sub>
        <SetupView setup={reply.setup} digits={digits} />
      </div>

      <div>
        <Sub>Previous day and week</Sub>
        {reply.levels ? (
          <dl>
            <Row label="Previous day high">{reply.levels.previous_day_high === null ? "None" : fmtPrice(reply.levels.previous_day_high, digits)}</Row>
            <Row label="Previous day low">{reply.levels.previous_day_low === null ? "None" : fmtPrice(reply.levels.previous_day_low, digits)}</Row>
            <Row label="Previous week high">{reply.levels.previous_week_high === null ? "None" : fmtPrice(reply.levels.previous_week_high, digits)}</Row>
            <Row label="Previous week low">{reply.levels.previous_week_low === null ? "None" : fmtPrice(reply.levels.previous_week_low, digits)}</Row>
            <Row label="Previous day candle">
              {reply.levels.day_candle_open === null || reply.levels.days_back === null
                ? "None"
                : `opened ${fmtLocalDateTime(reply.levels.day_candle_open)}, ${fmtDaysBefore(reply.levels.days_back)} the analysed candle`}
            </Row>
            <Row label="Week built from">{reply.levels.week_candles} daily candles</Row>
          </dl>
        ) : (
          <p className="text-mute">There are no daily candles to take them from.</p>
        )}
        {levelsAreOld(reply.levels) ? (
          <p className="mt-2 text-mute">
            The newest complete daily candle is {reply.levels.days_back} days before the analysed candle (normally 1 to 4), so the previous day levels are out of
            date.
          </p>
        ) : null}
      </div>
      <Notes items={reply.warnings} />
    </div>
  );
}

// ---- one timeframe ---------------------------------------------------------------------------

function IndicatorsTile({ a, timeframe, digits }: { a: Snapshot; timeframe: Timeframe; digits: number | null }) {
  const i = a.indicators;
  const price = (n: number | null) => (n === null ? NOT_YET : fmtPrice(n, digits));
  const oscillator = (n: number | null) => (n === null ? NOT_YET : n.toFixed(1));
  const ratio = (n: number | null) => (n === null ? NOT_YET : n.toFixed(2));
  return (
    <Tile title="Indicators" aside={timeframe}>
      <dl>
        {i.ema.map((e) => (
          <Row key={e.period} label={`EMA ${e.period}`}>
            {price(e.value)}
          </Row>
        ))}
        <Row label="RSI">{oscillator(i.rsi)}</Row>
        <Row label="MACD line">{price(i.macd.macd)}</Row>
        <Row label="MACD signal">{price(i.macd.signal)}</Row>
        <Row label="MACD histogram">{price(i.macd.histogram)}</Row>
        <Row label="ATR (Wilder)">{price(i.atr.wilder)}</Row>
        <Row label="ATR (simple average)">{price(i.atr.sma)}</Row>
        <Row label="Bollinger upper">{price(i.bollinger.upper)}</Row>
        <Row label="Bollinger middle">{price(i.bollinger.middle)}</Row>
        <Row label="Bollinger lower">{price(i.bollinger.lower)}</Row>
        <Row label="Bollinger %B">{ratio(i.bollinger.percent_b)}</Row>
        <Row label="Bollinger bandwidth">{i.bollinger.bandwidth === null ? NOT_YET : `${(i.bollinger.bandwidth * 100).toFixed(2)}%`}</Row>
        <Row label="Stochastic %K">{oscillator(i.stochastic.k)}</Row>
        <Row label="Stochastic %D">{oscillator(i.stochastic.d)}</Row>
        <Row label="ADX">{oscillator(i.adx.adx)}</Row>
        <Row label="+DI">{oscillator(i.adx.plus_di)}</Row>
        <Row label="-DI">{oscillator(i.adx.minus_di)}</Row>
        <Row label="VWAP">{i.vwap.applicable ? price(i.vwap.value) : "Not reported on this timeframe"}</Row>
      </dl>
      <p className="mt-3 text-mute">
        {i.vwap.applicable && i.vwap.basis ? `VWAP uses ${i.vwap.basis}. ` : "VWAP is only reported for one-hour candles and shorter. "}
        A reading that needs more candles than are stored is left empty, never shown as zero.
      </p>
    </Tile>
  );
}

function StructureTile({ a, timeframe, digits }: { a: Snapshot; timeframe: Timeframe; digits: number | null }) {
  const s = a.structure;
  const price = (n: number) => fmtPrice(n, digits);
  const swing = (x: Snapshot["structure"]["last_swing_high"]) => (x ? `${price(x.price)}, candle opened ${fmtLocalDateTime(x.time)}` : "None confirmed yet");
  return (
    <Tile title="Market structure" aside={timeframe}>
      <dl>
        <Row label="State">{s.state === null ? "Needs two swing highs and two swing lows" : s.state}</Row>
        <Row label="Swing pattern">{s.pattern ?? "None yet"}</Row>
        <Row label="Trend (from the last break)">{s.trend ?? "No break yet"}</Row>
        <Row label="Last swing high">{swing(s.last_swing_high)}</Row>
        <Row label="Last swing low">{swing(s.last_swing_low)}</Row>
        <Row label="Last break">
          {s.last_break ? `${s.last_break.kind} ${s.last_break.direction} at ${price(s.last_break.level)}, ${fmtBarsAgo(s.last_break.bars_ago)}` : "None yet"}
        </Row>
        <Row label="Dealing range">
          {s.dealing_range ? `${price(s.dealing_range.low)} to ${price(s.dealing_range.high)}` : "Needs a swing high above a swing low"}
        </Row>
        {s.dealing_range ? (
          <>
            <Row label="Equilibrium">{price(s.dealing_range.equilibrium)}</Row>
            <Row label="Close is in the">
              {s.dealing_range.zone} zone, {(s.dealing_range.position * 100).toFixed(0)}% of the way up the range
            </Row>
          </>
        ) : null}
      </dl>

      <div className="mt-4 space-y-4">
        <div>
          <Sub>Recent breaks</Sub>
          {s.recent_breaks.length === 0 ? (
            <p className="text-mute">None</p>
          ) : (
            <ul className="space-y-0.5">
              {s.recent_breaks.map((b) => (
                <li key={`${b.index}-${b.direction}`}>
                  {b.kind} {b.direction} at {price(b.level)}, {fmtLocalDateTime(b.time)}, {fmtBarsAgo(b.bars_ago)}
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <Sub>Open fair value gaps</Sub>
          {s.open_fair_value_gaps.length === 0 ? (
            <p className="text-mute">None</p>
          ) : (
            <ul className="space-y-0.5">
              {s.open_fair_value_gaps.map((g) => (
                <li key={g.formed_at}>
                  {g.direction} gap from {price(g.bottom)} to {price(g.top)} (size {price(g.size)}), formed {fmtLocalDateTime(g.time)}
                  {g.touched ? ", price has traded into it" : ", untouched"}
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <Sub>Open order blocks</Sub>
          {s.open_order_blocks.length === 0 ? (
            <p className="text-mute">None</p>
          ) : (
            <ul className="space-y-0.5">
              {s.open_order_blocks.map((o) => (
                <li key={`${o.source_index}-${o.direction}`}>
                  {o.direction} block from {price(o.bottom)} to {price(o.top)}, candle opened {fmtLocalDateTime(o.time)}, after a {o.trigger}
                  {o.touched ? ", price has traded into it" : ", untouched"}
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <Sub>Recent liquidity sweeps</Sub>
          {s.recent_sweeps.length === 0 ? (
            <p className="text-mute">None</p>
          ) : (
            <ul className="space-y-0.5">
              {s.recent_sweeps.map((w) => (
                <li key={`${w.index}-${w.side}`}>
                  Swing {w.side} swept at {price(w.level)}, wick {price(w.extent)} beyond
                  {w.count > 1 ? `, ${w.count} swings taken` : ""}
                  {w.of_equal_level ? ", an equal level" : ""}, {fmtBarsAgo(w.bars_ago)}
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <Sub>Open equal highs and lows</Sub>
          {s.equal_levels.length === 0 ? (
            <p className="text-mute">None</p>
          ) : (
            <ul className="space-y-0.5">
              {s.equal_levels.map((e) => (
                <li key={`${e.first_index}-${e.second_index}`}>
                  Equal {e.side === "high" ? "highs" : "lows"} at {price(e.level)}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Tile>
  );
}

function VolatilityTile({ a, timeframe, digits }: { a: Snapshot; timeframe: Timeframe; digits: number | null }) {
  const r = a.regime;
  const price = (n: number) => fmtPrice(n, digits);
  return (
    <Tile title="Volatility and breakouts" aside={timeframe}>
      <dl>
        <Row label="Volatility">{r.volatility ?? NOT_YET}</Row>
        <Row label="ATR compared with its recent average">{r.atr_ratio === null ? NOT_YET : r.atr_ratio.toFixed(2)}</Row>
        <Row label="Latest breakout">
          {r.breakout ? `${r.breakout.direction} through ${price(r.breakout.level)}, ${fmtBarsAgo(r.breakout.bars_ago)}` : "None in the recent window"}
        </Row>
        <Row label="Latest failed breakout">
          {r.failed_breakout
            ? `${r.failed_breakout.direction} through ${price(r.failed_breakout.level)}, back inside ${fmtBarsAgo(r.failed_breakout.bars_ago)}`
            : "None in the recent window"}
        </Row>
      </dl>
    </Tile>
  );
}

function SettingsTile({ a }: { a: Snapshot }) {
  return (
    <Tile title="Settings used">
      <dl>
        {Object.entries(a.parameters).map(([key, value]) => (
          <Row key={key} label={PARAMETER_LABELS[key] ?? words(key)}>
            {Array.isArray(value) ? value.join(", ") : value}
          </Row>
        ))}
      </dl>
      <p className="mt-3 text-mute">These are the backend's settings. This page cannot change them.</p>
    </Tile>
  );
}

export function Analysis() {
  const [timeframe, setTimeframe] = useState<Timeframe>("M15");
  const symbol = usePoller(api.symbol, 60000);
  const digits = symbol.data?.digits ?? null;
  const mtf = usePoller((signal) => api.multiTimeframe(ANALYSIS_CANDLES, signal), 15000);
  const one = usePoller((signal) => api.analysis(timeframe, ANALYSIS_CANDLES, signal), 10000, { key: timeframe });
  const reply = one.data && one.data.timeframe === timeframe ? one.data : null;
  const snapshot = reply?.analysis ?? null;

  return (
    <div className="grid grid-cols-2 gap-px bg-line max-lg:grid-cols-1">
      <header className="col-span-2 bg-panel px-4 py-3 max-lg:col-span-1">
        <h1 className="text-[18px] font-semibold">Analysis</h1>
        <p className="mt-1 max-w-3xl text-mute">
          Measured by the backend from the closed candles it has stored. It describes what price has done. It is not a signal, and nothing on this page places an
          order.
        </p>
      </header>

      <Tile
        title="All timeframes"
        className="col-span-2 max-lg:col-span-1"
        aside={mtf.data?.as_of ? `As of ${fmtLocalDateTime(mtf.data.as_of)}` : undefined}
      >
        <MtfView reply={mtf.data} error={mtf.error} digits={digits} />
      </Tile>

      <section aria-label="One timeframe" className="col-span-2 flex flex-wrap items-center gap-x-6 gap-y-2 bg-panel px-4 py-2.5 max-lg:col-span-1">
        <h2 className="text-[15px] font-semibold">One timeframe</h2>
        <TimeframePicker value={timeframe} onChange={setTimeframe} />
        <span className="text-mute">Times in {viewerTimeZone()}.</span>
        {snapshot ? (
          <span className="text-mute">
            As of the close of the {timeframe} candle that opened {fmtLocalDateTime(snapshot.as_of.time)}, from {snapshot.bars_used} stored candles.
          </span>
        ) : null}
      </section>

      {snapshot ? (
        <>
          <IndicatorsTile a={snapshot} timeframe={timeframe} digits={digits} />
          <StructureTile a={snapshot} timeframe={timeframe} digits={digits} />
          <VolatilityTile a={snapshot} timeframe={timeframe} digits={digits} />
          <SettingsTile a={snapshot} />
        </>
      ) : (
        <div className="col-span-2 bg-panel p-4 max-lg:col-span-1">
          {reply ? (
            <p role="status" className="text-mute">
              Nothing to analyse. {reply.warnings.join(" ")}
            </p>
          ) : (
            <NoData error={one.error} what={`the ${timeframe} analysis`} />
          )}
        </div>
      )}
      {reply && snapshot && reply.warnings.length > 0 ? (
        <div className="col-span-2 bg-panel px-4 py-3 max-lg:col-span-1">
          <Notes items={reply.warnings} />
        </div>
      ) : null}
    </div>
  );
}
