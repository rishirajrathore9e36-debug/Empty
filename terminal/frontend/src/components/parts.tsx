import type { ReactNode } from "react";
import type { Bias } from "../api/analysisTypes";
import type { ApiError } from "../api/http";
import type { Tone } from "../lib/status";

const glyph: Record<Tone, string> = { ok: "●", warn: "◐", bad: "✖", idle: "○" };
const color: Record<Tone, string> = { ok: "text-up", warn: "text-warn", bad: "text-down", idle: "text-mute" };

export const BIAS_LOOK: Record<Bias, { glyph: string; color: string; word: string }> = {
  bullish: { glyph: "▲", color: "text-up", word: "bullish" },
  bearish: { glyph: "▼", color: "text-down", word: "bearish" },
  neutral: { glyph: "●", color: "text-mute", word: "neutral" },
  insufficient_data: { glyph: "○", color: "text-mute", word: "not enough data" },
};

/** A bias with a glyph and a word, so it never depends on colour alone. */
export function BiasLabel({ bias }: { bias: Bias }) {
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

/** A state with a glyph and a word, so it never depends on colour alone. */
export function Pill({ tone, children, title }: { tone: Tone; children: ReactNode; title?: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap" title={title}>
      <span aria-hidden="true" className={color[tone]}>
        {glyph[tone]}
      </span>
      <span>{children}</span>
    </span>
  );
}

export function Tile({
  title,
  aside,
  children,
  className = "",
}: {
  title: string;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`bg-panel p-4 ${className}`}>
      <header className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="text-[13px] font-semibold text-text">{title}</h2>
        {aside ? <div className="text-mute">{aside}</div> : null}
      </header>
      {children}
    </section>
  );
}

/**
 * Something the backend cannot supply yet. A dashed outline, the word "Not available" and the stage
 * that builds it. Never a zero, never sample data.
 */
export function Unavailable({
  what,
  stage,
  needs,
}: {
  what?: string;
  stage: number | null;
  needs: string;
}) {
  return (
    <div role="note" className="border border-dashed border-line px-3 py-2">
      {what ? <div className="text-text">{what}</div> : null}
      <div className="text-mute">Not available</div>
      <div className="text-mute">
        Needs {needs}
        {stage === null ? ", which is not scheduled yet." : ` (Stage ${stage}).`}
      </div>
    </div>
  );
}

/** Says why a live value is missing: the backend's own message, or that the first answer is still on its way. */
export function NoData({ error, what }: { error: ApiError | null; what: string }) {
  return (
    <p className="text-mute" role={error ? "alert" : undefined}>
      {error ? error.message : `Loading ${what}.`}
    </p>
  );
}

export function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line/60 py-1 last:border-b-0">
      <dt className="text-mute">{label}</dt>
      <dd className="text-right tabular-nums">{children}</dd>
    </div>
  );
}
