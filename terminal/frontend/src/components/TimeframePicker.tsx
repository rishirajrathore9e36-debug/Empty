import { TIMEFRAMES, type Timeframe } from "../api/types";

/** One button per timeframe the backend stores. The pressed one is marked for assistive technology as well as by colour. */
export function TimeframePicker({ value, onChange }: { value: Timeframe; onChange: (timeframe: Timeframe) => void }) {
  return (
    <div role="group" aria-label="Timeframe" className="flex gap-1">
      {TIMEFRAMES.map((tf) => (
        <button
          key={tf}
          type="button"
          aria-pressed={tf === value}
          onClick={() => onChange(tf)}
          className={`cursor-pointer border px-2.5 py-1 ${tf === value ? "border-brass text-brass" : "border-line text-mute hover:text-text"}`}
        >
          {tf}
        </button>
      ))}
    </div>
  );
}
