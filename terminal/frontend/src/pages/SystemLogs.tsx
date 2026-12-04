import { useMemo, useState } from "react";
import { LEVELS, type ActivityEvent, type Level } from "../api/types";
import { EventLine } from "../components/EventLine";
import { Pill } from "../components/parts";
import { CATEGORIES, filterEvents } from "../lib/events";
import { useActivity } from "../state/Activity";

const SHOWN = 500;

export function SystemLogs() {
  const { events, stream, historyError } = useActivity();
  const [category, setCategory] = useState("all");
  const [minLevel, setMinLevel] = useState<Level>("debug");
  const [text, setText] = useState("");
  const [open, setOpen] = useState<ReadonlySet<number>>(new Set());
  const [frozen, setFrozen] = useState<ActivityEvent[] | null>(null);

  const source = frozen ?? events;
  const prefix = CATEGORIES.find((c) => c.id === category)?.prefix ?? "";
  const rows = useMemo(() => filterEvents(source, { prefix, minLevel, text }), [source, prefix, minLevel, text]);
  const waiting = frozen ? events.filter((e) => e.seq > (frozen[0]?.seq ?? 0)).length : 0;

  const toggle = (seq: number) =>
    setOpen((previous) => {
      const next = new Set(previous);
      if (!next.delete(seq)) next.add(seq);
      return next;
    });

  return (
    <div className="flex min-h-full flex-col bg-panel">
      <header className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-line px-4 py-3">
        <h1 className="text-[15px] font-semibold">System logs</h1>
        <Pill tone={stream === "live" ? "ok" : stream === "stopped" ? "idle" : "warn"}>Activity stream: {stream}</Pill>
        <button
          type="button"
          onClick={() => setFrozen(frozen ? null : events)}
          className="cursor-pointer border border-line px-3 py-1 hover:border-brass"
        >
          {frozen ? `Resume${waiting > 0 ? ` (${waiting} new)` : ""}` : "Pause"}
        </button>
      </header>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-2.5">
        <div role="group" aria-label="Kind of event" className="flex flex-wrap gap-1">
          {CATEGORIES.map((c) =>
            c.stage === null ? (
              <button
                key={c.id}
                type="button"
                aria-pressed={c.id === category}
                onClick={() => setCategory(c.id)}
                className={`cursor-pointer border px-2.5 py-1 ${c.id === category ? "border-brass text-brass" : "border-line text-mute hover:text-text"}`}
              >
                {c.label}
              </button>
            ) : (
              <button
                key={c.id}
                type="button"
                disabled
                title={`No events of this kind exist yet. They start with Stage ${c.stage}.`}
                className="cursor-not-allowed border border-dashed border-line px-2.5 py-1 text-mute"
              >
                {c.label}, Stage {c.stage}
              </button>
            ),
          )}
        </div>
        <label className="flex items-center gap-2 text-mute">
          Level
          <select
            value={minLevel}
            onChange={(e) => setMinLevel(e.target.value as Level)}
            className="border border-line bg-ink px-2 py-1 text-text"
          >
            {LEVELS.map((l) => (
              <option key={l} value={l}>
                {l} and above
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-mute">
          Search
          <input
            type="search"
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="w-56 border border-line bg-ink px-2 py-1 text-text"
          />
        </label>
      </div>

      {historyError ? (
        <p role="alert" className="border-b border-down bg-down/10 px-4 py-2 text-down">
          {historyError}
        </p>
      ) : null}

      {rows.length === 0 ? (
        <p className="px-4 py-6 text-mute">
          {events.length === 0 ? "No events yet. They appear here the moment the backend records them." : "No events match these filters."}
        </p>
      ) : (
        <ul aria-label="Events" className="min-h-0 flex-1 overflow-y-auto">
          {rows.slice(0, SHOWN).map((event) => (
            <EventLine key={event.seq} event={event} open={open.has(event.seq)} onToggle={() => toggle(event.seq)} />
          ))}
        </ul>
      )}

      <footer className="border-t border-line px-4 py-2 text-mute">
        Showing {Math.min(rows.length, SHOWN)} of {rows.length} matching events. This tab keeps the newest 1000; the backend keeps all of them.
      </footer>
    </div>
  );
}
