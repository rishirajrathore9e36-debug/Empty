export function decimalsOf(n: number): number {
  const s = String(n);
  if (s.includes("e")) return 6;
  const dot = s.indexOf(".");
  return dot === -1 ? 0 : Math.min(8, s.length - dot - 1);
}

/** Prices keep the broker's own number of digits. Without it, the number is shown as received. */
export function fmtPrice(n: number, digits: number | null): string {
  const d = digits ?? decimalsOf(n);
  return n.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: false });
}

export function fmtAge(seconds: number | null): string {
  if (seconds === null) return "age unknown";
  const s = Math.max(0, seconds);
  if (s < 60) return `${s.toFixed(1)} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${Math.floor(s % 60)} s`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
  return `${Math.floor(s / 86400)} d`;
}

const clock = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
const dayAndTime = new Intl.DateTimeFormat(undefined, {
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
const hourMinute = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });

/** HH:MM:SS in the viewer's own time zone. */
export function fmtClock(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : clock.format(d);
}

export const fmtLocalDateTime = (epochSeconds: number): string => dayAndTime.format(new Date(epochSeconds * 1000));
export const fmtTickMark = (epochSeconds: number): string => hourMinute.format(new Date(epochSeconds * 1000));

export function viewerTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "local time";
}

/** UTC+02:00 style label for a clock offset in seconds. */
export function fmtOffset(seconds: number): string {
  const sign = seconds < 0 ? "-" : "+";
  const a = Math.abs(seconds);
  const hh = String(Math.floor(a / 3600)).padStart(2, "0");
  const mm = String(Math.floor((a % 3600) / 60)).padStart(2, "0");
  return `UTC${sign}${hh}:${mm}`;
}

export function fmtMoney(n: number, currency: string | null): string {
  if (currency && /^[A-Z]{3}$/.test(currency)) {
    try {
      return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(n);
    } catch {
      // an unknown currency code: fall through to the plain form
    }
  }
  const plain = n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return currency ? `${plain} ${currency}` : plain;
}

/** "on the newest candle", "1 candle ago", "29 candles ago". */
export function fmtBarsAgo(n: number): string {
  if (n === 0) return "on the newest candle";
  return n === 1 ? "1 candle ago" : `${n} candles ago`;
}

/** A score between -1 and 1 with its sign: +0.33, -0.03 and 0.00 (never -0.00). */
export function fmtScore(n: number): string {
  const text = n.toFixed(2);
  const rounded = Number(text);
  return rounded > 0 ? `+${text}` : rounded === 0 ? "0.00" : text;
}

/** "1 day before", "3 days before": how far a daily candle is from the candle that was analysed. */
export const fmtDaysBefore = (n: number): string => `${n} ${n === 1 ? "day" : "days"} before`;

/** A share between 0 and 1 as a whole percentage. */
export const fmtShare = (n: number): string => `${Math.round(n * 100)}%`;
