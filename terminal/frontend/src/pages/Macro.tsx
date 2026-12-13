import type { ReactNode } from "react";
import type { Bias } from "../api/analysisTypes";
import { api } from "../api/endpoints";
import type { ApiError } from "../api/http";
import type {
  BiasReply,
  CalendarBlock,
  CalendarEvent,
  CalendarReply,
  DataState,
  Factor,
  FactorDirection,
  Impact,
  RestrictionReply,
  Series,
  SeriesReply,
} from "../api/macroTypes";
import { BiasLabel, NoData, Pill, Row, Tile } from "../components/parts";
import { fmtChange, fmtIsoLocal, fmtIsoUtc, fmtNumber, fmtScore, viewerTimeZone } from "../lib/format";
import type { Tone } from "../lib/status";
import { usePoller } from "../state/poller";

const STATE_LOOK: Record<DataState, { tone: Tone; word: string }> = {
  ok: { tone: "ok", word: "current" },
  stale: { tone: "warn", word: "stale" },
  unavailable: { tone: "idle", word: "unavailable" },
};

const DIRECTION_LOOK: Record<FactorDirection, { glyph: string; color: string; word: string }> = {
  bullish: { glyph: "▲", color: "text-up", word: "bullish" },
  bearish: { glyph: "▼", color: "text-down", word: "bearish" },
  neutral: { glyph: "●", color: "text-mute", word: "neutral" },
  context: { glyph: "◇", color: "text-mute", word: "context only" },
  unavailable: { glyph: "○", color: "text-mute", word: "unavailable" },
};

const IMPACT_WORD: Record<Impact, string> = { high: "high", medium: "medium", low: "low", unknown: "unknown" };

/** Only plain web links are made clickable. Anything else is shown as text. */
const safeHref = (url: string | null): string | null => (url && /^https:\/\/[^\s]+$/.test(url) ? url : null);

function Sub({ children }: { children: ReactNode }) {
  return <h3 className="mb-1.5 text-[13px] font-semibold text-text">{children}</h3>;
}

function Stamp({ iso }: { iso: string }) {
  return (
    <>
      <div>{fmtIsoLocal(iso)}</div>
      <div className="text-mute">{fmtIsoUtc(iso)}</div>
    </>
  );
}

function DirectionLabel({ direction }: { direction: FactorDirection }) {
  const look = DIRECTION_LOOK[direction];
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span aria-hidden="true" className={look.color}>
        {look.glyph}
      </span>
      <span>{look.word}</span>
    </span>
  );
}

const voteWord = (vote: number | null): string => (vote === null ? "no vote" : vote > 0 ? "bullish" : vote < 0 ? "bearish" : "neutral");

// ---- the bias ----------------------------------------------------------------------------------

function FactorItem({ f }: { f: Factor }) {
  return (
    <li className="border-t border-line/60 py-2 first:border-t-0">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <DirectionLabel direction={f.direction} />
        <span className="font-semibold text-text">{f.title}</span>
      </div>
      <p className="mt-0.5 max-w-3xl">{f.explanation}</p>
      {f.points.length > 0 ? (
        <ul className="mt-1 text-mute" aria-label={`Data behind ${f.title}`}>
          {f.points.map((p) => (
            <li key={`${p.label}-${p.period}`}>
              {p.label}, {p.period}: {fmtNumber(p.value)}
              {p.unit ? ` ${p.unit}` : ""}
              {p.source ? ` (${p.source})` : ""}
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

function BiasTile({ reply, error }: { reply: BiasReply | null; error: ApiError | null }) {
  if (!reply) {
    return (
      <Tile title="Macro bias" className="col-span-2 max-lg:col-span-1">
        <NoData error={error} what="the macro bias" />
      </Tile>
    );
  }
  const readable = reply.factors.filter((f) => f.direction !== "unavailable");
  const missing = reply.factors.filter((f) => f.direction === "unavailable");
  const byFamily = (family: string) => reply.factors.filter((f) => f.family === family && f.direction !== "unavailable");
  return (
    <Tile title="Macro bias" className="col-span-2 max-lg:col-span-1" aside={`Worked out at ${fmtIsoLocal(reply.computed_at)}`}>
      <dl className="max-w-xl">
        <Row label="Bias for gold">
          <BiasLabel bias={reply.bias as Bias} />
        </Row>
        <Row label="Score">{reply.score === null ? "Not enough data" : fmtScore(reply.score)}</Row>
        <Row label="Families that voted">
          {reply.voting} of {reply.families.length}
        </Row>
      </dl>
      <p className="mt-2 max-w-3xl text-mute">{reply.caveat}</p>

      <div className="mt-4 overflow-x-auto">
        <table aria-label="Votes by family" className="w-full min-w-[640px] border-collapse text-left">
          <thead className="text-mute">
            <tr>
              <th className="py-1 pr-3 font-normal">Family</th>
              <th className="py-1 pr-3 font-normal">Vote</th>
              <th className="py-1 pr-3 font-normal">Weight</th>
              <th className="py-1 font-normal">Why</th>
            </tr>
          </thead>
          <tbody>
            {reply.families.map((f) => (
              <tr key={f.family} className="border-t border-line/60 align-top">
                <th scope="row" className="py-1.5 pr-3 text-left font-normal">
                  {f.label}
                </th>
                <td className="py-1.5 pr-3">{voteWord(f.vote)}</td>
                <td className="py-1.5 pr-3 tabular-nums">{f.weight.toFixed(2)}</td>
                <td className="py-1.5 text-mute">{f.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-x-8 gap-y-4 max-lg:grid-cols-1">
        <div>
          <Sub>The data behind each vote</Sub>
          {readable.length === 0 ? (
            <p className="text-mute">Nothing could be read, so there is nothing to show.</p>
          ) : (
            reply.families.map((family) =>
              byFamily(family.family).length === 0 ? null : (
                <section key={family.family} aria-label={family.label} className="mb-3">
                  <h4 className="text-mute">{family.label}</h4>
                  <ul>
                    {byFamily(family.family).map((f) => (
                      <FactorItem key={f.id} f={f} />
                    ))}
                  </ul>
                </section>
              ),
            )
          )}
          {readable.some((f) => f.family === "context") ? (
            <section aria-label="Context" className="mb-3">
              <h4 className="text-mute">Context</h4>
              <ul>
                {readable
                  .filter((f) => f.family === "context")
                  .map((f) => (
                    <FactorItem key={f.id} f={f} />
                  ))}
              </ul>
            </section>
          ) : null}
        </div>
        <div>
          <Sub>Could not be read</Sub>
          <ul className="space-y-1.5" aria-label="Factors that could not be read">
            {missing.map((f) => (
              <li key={f.id}>
                <span className="text-text">{f.title}</span>
                <div className="text-mute">{f.explanation}</div>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Tile>
  );
}

// ---- the news restriction and what is coming -----------------------------------------------------

const RESTRICTION_LOOK = {
  clear: { tone: "ok" as Tone, word: "clear" },
  restricted: { tone: "bad" as Tone, word: "restricted" },
  unknown: { tone: "warn" as Tone, word: "unknown" },
};

function RestrictionTile({ reply, error }: { reply: RestrictionReply | null; error: ApiError | null }) {
  if (!reply) {
    return (
      <Tile title="News restriction">
        <NoData error={error} what="the news restriction" />
      </Tile>
    );
  }
  const look = RESTRICTION_LOOK[reply.state];
  return (
    <Tile title="News restriction" aside={`Checked at ${fmtIsoLocal(reply.checked_at)}`}>
      <p className="text-[15px]">
        <Pill tone={look.tone}>{look.word}</Pill>
      </p>
      <p className="mt-1">{reply.reason}</p>
      {reply.state === "unknown" ? (
        <p className="mt-1 text-mute">Unknown is not clear. When trading is gated (Stage 9) it will be treated like restricted.</p>
      ) : null}
      <dl className="mt-3">
        <Row label="Window">
          {reply.window.before_minutes} min before to {reply.window.after_minutes} min after
        </Row>
        <Row label="Impact levels">{reply.window.impacts.join(", ")}</Row>
        {reply.restricted_until ? <Row label="Restricted until">{fmtIsoLocal(reply.restricted_until)}</Row> : null}
        <Row label="Next matching release">
          {reply.next_event ? `${reply.next_event.name}, ${fmtIsoLocal(reply.next_event.release_time)}` : "None in the calendar"}
        </Row>
        <Row label="Calendar covers until">{reply.covers_until ? fmtIsoLocal(reply.covers_until) : "No calendar"}</Row>
      </dl>
      {reply.active.length > 0 ? (
        <ul className="mt-2" aria-label="Releases inside their window">
          {reply.active.map((e) => (
            <li key={`${e.name}-${e.release_time}`}>
              {e.name} at {fmtIsoLocal(e.release_time)} ({IMPACT_WORD[e.impact]} impact)
            </li>
          ))}
        </ul>
      ) : null}
    </Tile>
  );
}

function UpcomingTile({ reply }: { reply: BiasReply | null }) {
  const up = reply?.upcoming_events;
  return (
    <Tile title="Coming up" aside={up ? `Next ${up.hours} hours, ${up.impacts.join(" and ")} impact` : undefined}>
      {!up ? (
        <p className="text-mute">Loading the upcoming releases.</p>
      ) : up.calendar_state === "unavailable" ? (
        <p className="text-mute">The calendar is unavailable, so the upcoming releases are not known.</p>
      ) : up.events.length === 0 ? (
        <p className="text-mute">No matching release is listed in this time.{up.calendar_state === "stale" ? " The calendar is stale, so this may be incomplete." : ""}</p>
      ) : (
        <ul aria-label="Upcoming releases" className="space-y-1.5">
          {up.events.map((e) => (
            <li key={`${e.name}-${e.release_time}`}>
              <span className="text-text">{e.name}</span>
              <div className="text-mute">
                {fmtIsoLocal(e.release_time)}, {fmtIsoUtc(e.release_time)}
                {e.forecast !== null ? `, forecast ${fmtNumber(e.forecast)}${e.unit ? ` ${e.unit}` : ""}` : ", no forecast in the file"}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Tile>
  );
}

// ---- the calendar --------------------------------------------------------------------------------

const figure = (value: number | null, unit: string | null, none: string): string => (value === null ? none : `${fmtNumber(value)}${unit ? ` ${unit}` : ""}`);

const SURPRISE_WORD = { above: "above the forecast", below: "below the forecast", in_line: "in line with the forecast" };

function resultOf(e: CalendarEvent): string {
  if (!e.released) return "not released yet";
  if (e.surprise) return SURPRISE_WORD[e.surprise];
  return e.actual === null ? "no actual in the file" : "no forecast to compare with";
}

function CalendarState({ block }: { block: CalendarBlock }) {
  const look = STATE_LOOK[block.state];
  return (
    <div className="mb-3">
      <Pill tone={look.tone}>Calendar {look.word}</Pill>
      {block.reason ? <span className="ml-2 text-mute">{block.reason}</span> : null}
      <dl className="mt-2 max-w-xl">
        <Row label="Source">{block.source ?? "None"}</Row>
        <Row label="File last written">{block.data_timestamp ? `${fmtIsoLocal(block.data_timestamp)}, ${fmtIsoUtc(block.data_timestamp)}` : "Not known"}</Row>
      </dl>
    </div>
  );
}

function CalendarTile({ reply, error }: { reply: CalendarReply | null; error: ApiError | null }) {
  if (!reply) {
    return (
      <Tile title="Economic calendar" className="col-span-2 max-lg:col-span-1">
        <NoData error={error} what="the economic calendar" />
      </Tile>
    );
  }
  return (
    <Tile
      title="Economic calendar"
      className="col-span-2 max-lg:col-span-1"
      aside={`${reply.events.length} of ${reply.total_events} releases, ${fmtIsoLocal(reply.window.from)} to ${fmtIsoLocal(reply.window.to)}`}
    >
      <CalendarState block={reply.calendar} />
      {reply.events.length === 0 ? (
        <p className="text-mute">
          {reply.calendar.state === "unavailable"
            ? "There is no calendar to show. Nothing is filled in."
            : "No release in the file falls inside this window."}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table aria-label="Releases" className="w-full min-w-[820px] border-collapse text-left">
            <thead className="text-mute">
              <tr>
                <th className="py-1 pr-3 font-normal">Time</th>
                <th className="py-1 pr-3 font-normal">Release</th>
                <th className="py-1 pr-3 font-normal">Impact</th>
                <th className="py-1 pr-3 font-normal">Actual</th>
                <th className="py-1 pr-3 font-normal">Forecast</th>
                <th className="py-1 pr-3 font-normal">Previous</th>
                <th className="py-1 font-normal">Result</th>
              </tr>
            </thead>
            <tbody>
              {reply.events.map((e) => (
                <tr key={`${e.name}-${e.release_time}`} className="border-t border-line/60 align-top">
                  <td className="py-1.5 pr-3">
                    <Stamp iso={e.release_time} />
                  </td>
                  <th scope="row" className="py-1.5 pr-3 text-left font-normal" title={e.relevance ?? undefined}>
                    <div className="text-text">{e.name}</div>
                    {e.country ? <div className="text-mute">{e.country}</div> : null}
                  </th>
                  <td className="py-1.5 pr-3">{IMPACT_WORD[e.impact]}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{figure(e.actual, e.unit, e.released ? "not in the file" : "not released")}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{figure(e.forecast, e.unit, "no forecast")}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{figure(e.previous, e.unit, "none")}</td>
                  <td className="py-1.5 text-mute">{resultOf(e)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {reply.calendar.rejected_total > 0 ? (
        <div className="mt-3" role="note">
          <Sub>
            {reply.calendar.rejected_total} {reply.calendar.rejected_total === 1 ? "row" : "rows"} of the file could not be read
          </Sub>
          <ul className="text-mute" aria-label="Rejected rows">
            {reply.calendar.rejected.map((r) => (
              <li key={r.line}>
                Line {r.line}: {r.reason}
              </li>
            ))}
          </ul>
          {reply.calendar.rejected_total > reply.calendar.rejected.length ? (
            <p className="text-mute">The rest are not listed here.</p>
          ) : null}
        </div>
      ) : null}
    </Tile>
  );
}

// ---- the series ----------------------------------------------------------------------------------

function SeriesRow({ s }: { s: Series }) {
  const look = STATE_LOOK[s.state];
  const link = safeHref(s.source_url);
  return (
    <tr className="border-t border-line/60 align-top">
      <th scope="row" className="py-1.5 pr-3 text-left font-normal">
        <div className="text-text">{s.label}</div>
        <div className="text-mute">{s.unit}</div>
        {s.note ? <div className="text-mute">{s.note}</div> : null}
        {s.relevance ? <div className="mt-0.5 max-w-sm text-mute">{s.relevance}</div> : null}
      </th>
      <td className="py-1.5 pr-3 tabular-nums">
        {s.latest ? (
          <>
            <div className="text-text">{fmtNumber(s.latest.value)}</div>
            <div className="text-mute">{s.latest.period}</div>
          </>
        ) : (
          <span className="text-mute">Unavailable</span>
        )}
      </td>
      <td className="py-1.5 pr-3 tabular-nums">
        {s.previous ? (
          <>
            <div>{fmtNumber(s.previous.value)}</div>
            <div className="text-mute">{s.previous.period}</div>
          </>
        ) : (
          <span className="text-mute">{s.latest ? "None" : "Unavailable"}</span>
        )}
      </td>
      <td className="py-1.5 pr-3 tabular-nums">{s.change === null ? <span className="text-mute">{s.latest ? "None" : "Unavailable"}</span> : fmtChange(s.change)}</td>
      <td className="py-1.5 pr-3">
        <Pill tone={look.tone}>{look.word}</Pill>
        {s.reason ? <div className="mt-0.5 max-w-xs text-mute">{s.reason}</div> : null}
      </td>
      <td className="py-1.5 text-mute">
        {s.source ? (link ? <a className="underline" href={link} target="_blank" rel="noopener noreferrer">{s.source}</a> : s.source) : "No source"}
        {s.source && s.fetched_at ? <div>checked {fmtIsoLocal(s.fetched_at)}</div> : null}
      </td>
    </tr>
  );
}

function SeriesTile({ reply, error }: { reply: SeriesReply | null; error: ApiError | null }) {
  if (!reply) {
    return (
      <Tile title="Yields, the dollar and economic data" className="col-span-2 max-lg:col-span-1">
        <NoData error={error} what="the macro series" />
      </Tile>
    );
  }
  const none = reply.provider.name === "none";
  return (
    <Tile
      title="Yields, the dollar and economic data"
      className="col-span-2 max-lg:col-span-1"
      aside={none ? "No data provider is configured" : `${reply.provider.source ?? reply.provider.name}, checked at most every ${Math.round(reply.provider.refresh_seconds / 60)} min`}
    >
      <div className="overflow-x-auto">
        <table aria-label="Series" className="w-full min-w-[900px] border-collapse text-left">
          <thead className="text-mute">
            <tr>
              <th className="py-1 pr-3 font-normal">Series</th>
              <th className="py-1 pr-3 font-normal">Latest</th>
              <th className="py-1 pr-3 font-normal">Previous</th>
              <th className="py-1 pr-3 font-normal">Change</th>
              <th className="py-1 pr-3 font-normal">State</th>
              <th className="py-1 font-normal">Source</th>
            </tr>
          </thead>
          <tbody>
            {reply.series.map((s) => (
              <SeriesRow key={s.id} s={s} />
            ))}
          </tbody>
        </table>
      </div>
    </Tile>
  );
}

function NoticeTile({ reply }: { reply: SeriesReply | null }) {
  if (!reply) return null;
  const terms = safeHref(reply.provider.terms_url);
  return (
    <Tile title="Not provided" className="col-span-2 max-lg:col-span-1">
      <ul className="space-y-1.5" aria-label="Topics with no data provider">
        {reply.not_provided.map((n) => (
          <li key={n.id}>
            <span className="text-text">{n.title}</span>
            <div className="text-mute">{n.reason}</div>
          </li>
        ))}
      </ul>
      {reply.provider.notice ? (
        <p className="mt-4 text-mute" role="note">
          {reply.provider.notice}
          {terms ? (
            <>
              {" "}
              <a className="underline" href={terms} target="_blank" rel="noopener noreferrer">
                Terms of use
              </a>
              .
            </>
          ) : null}
        </p>
      ) : null}
    </Tile>
  );
}

export function Macro() {
  const series = usePoller(api.macroSeries, 60000);
  const calendar = usePoller(api.macroCalendar, 30000);
  const bias = usePoller(api.macroBias, 60000);
  const restriction = usePoller(api.macroRestriction, 15000);
  return (
    <div className="grid grid-cols-2 gap-px bg-line max-lg:grid-cols-1">
      <header className="col-span-2 bg-panel px-4 py-3 max-lg:col-span-1">
        <h1 className="text-[18px] font-semibold">Macro</h1>
        <p className="mt-1 max-w-3xl text-mute">
          Rates, the dollar, Fed policy and scheduled releases, read by the backend from a data provider and from a calendar file you supply. Where a source is not
          available it says so: nothing is estimated, and nothing here is written by an AI. Times in {viewerTimeZone()}, with UTC beside them. This page does not place
          orders.
        </p>
      </header>
      <BiasTile reply={bias.data} error={bias.error} />
      <RestrictionTile reply={restriction.data} error={restriction.error} />
      <UpcomingTile reply={bias.data} />
      <CalendarTile reply={calendar.data} error={calendar.error} />
      <SeriesTile reply={series.data} error={series.error} />
      <NoticeTile reply={series.data} />
    </div>
  );
}
