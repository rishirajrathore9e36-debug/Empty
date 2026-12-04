import { LEVELS, type ActivityEvent, type Level } from "../api/types";

/** Newest first, one entry per sequence number, at most `limit` entries. */
export function mergeEvents(prev: ActivityEvent[], incoming: ActivityEvent[], limit: number): ActivityEvent[] {
  const bySeq = new Map<number, ActivityEvent>();
  for (const e of prev) bySeq.set(e.seq, e);
  for (const e of incoming) bySeq.set(e.seq, e);
  return [...bySeq.values()].sort((a, b) => b.seq - a.seq).slice(0, limit);
}

export interface Category {
  id: string;
  label: string;
  prefix: string;
  /** Stage that will produce these events. Null: events of this kind exist today. */
  stage: number | null;
}

export const CATEGORIES: Category[] = [
  { id: "all", label: "All", prefix: "", stage: null },
  { id: "system", label: "System", prefix: "system.", stage: null },
  { id: "safety", label: "Safety", prefix: "safety.", stage: null },
  { id: "market", label: "Market data", prefix: "marketdata.", stage: null },
  { id: "api", label: "API", prefix: "api.", stage: null },
  { id: "agent", label: "Agent", prefix: "agent.", stage: 7 },
  { id: "risk", label: "Risk", prefix: "risk.", stage: 9 },
  { id: "execution", label: "Execution", prefix: "execution.", stage: 10 },
];

export interface EventFilter {
  prefix: string;
  minLevel: Level;
  text: string;
}

export function filterEvents(events: ActivityEvent[], f: EventFilter): ActivityEvent[] {
  const min = LEVELS.indexOf(f.minLevel);
  const needle = f.text.trim().toLowerCase();
  return events.filter(
    (e) =>
      e.type.startsWith(f.prefix) &&
      LEVELS.indexOf(e.level) >= min &&
      (needle === "" || `${e.type} ${e.message} ${e.source}`.toLowerCase().includes(needle)),
  );
}
