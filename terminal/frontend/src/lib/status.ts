import type { Freshness, Level } from "../api/types";

export type Tone = "ok" | "warn" | "bad" | "idle";

/** Broker and market data states from /api/health. "Not configured" is neutral, everything else that is not ok is a problem. */
export function componentTone(status: string): Tone {
  if (status === "ok") return "ok";
  if (status === "delayed") return "warn";
  if (status === "not_configured") return "idle";
  return "bad";
}

export function freshnessTone(f: Freshness): Tone {
  if (f === "fresh") return "ok";
  if (f === "delayed") return "warn";
  if (f === "unknown") return "idle";
  return "bad";
}

export const freshnessWord: Record<Freshness, string> = {
  fresh: "live",
  delayed: "delayed",
  stale: "stale",
  clock_error: "clock error",
  unknown: "age unknown",
};

/** The price numerals fade as the data ages, so an old price cannot pass for a current one. */
export function priceOpacity(f: Freshness): number {
  switch (f) {
    case "fresh":
      return 1;
    case "delayed":
      return 0.7;
    case "unknown":
      return 0.5;
    default:
      return 0.38;
  }
}

export function levelTone(level: Level): Tone {
  if (level === "warning") return "warn";
  if (level === "error" || level === "critical") return "bad";
  return "idle";
}

export function words(status: string): string {
  return status.replace(/_/g, " ");
}
