import type { ActivityEvent } from "../api/types";
import { fmtClock } from "../lib/format";
import { levelTone } from "../lib/status";
import { Pill } from "./parts";

/** One backend event. Opening it shows the full record, including its data. */
export function EventLine({ event, open, onToggle }: { event: ActivityEvent; open: boolean; onToggle: () => void }) {
  return (
    <li className="border-b border-line/60">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="grid w-full cursor-pointer grid-cols-[4.5rem_6rem_minmax(0,15rem)_minmax(0,1fr)] items-baseline gap-x-3 px-2 py-1 text-left hover:bg-raised max-md:grid-cols-[4.5rem_minmax(0,1fr)]"
      >
        <time dateTime={event.ts} className="font-mono text-mute tabular-nums">
          {fmtClock(event.ts)}
        </time>
        <span className="max-md:hidden">
          <Pill tone={levelTone(event.level)}>{event.level}</Pill>
        </span>
        <span className="truncate font-mono text-mute max-md:hidden">{event.type}</span>
        <span className="truncate">{event.message}</span>
      </button>
      {open ? (
        <pre className="mx-2 mb-2 overflow-x-auto bg-ink p-3 font-mono text-[12px] text-mute">
          {JSON.stringify({ seq: event.seq, ts: event.ts, source: event.source, type: event.type, level: event.level, data: event.data }, null, 2)}
        </pre>
      ) : null}
    </li>
  );
}
