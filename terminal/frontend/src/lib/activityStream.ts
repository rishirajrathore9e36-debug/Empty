import { parseEvent, type ActivityEvent } from "../api/types";

export type StreamState = "connecting" | "live" | "reconnecting" | "stopped";

/** The part of a WebSocket this client uses, so tests can drive it without a network. */
export interface SocketLike {
  onopen: ((event?: unknown) => void) | null;
  onmessage: ((event: { data: unknown }) => void) | null;
  onclose: ((event?: unknown) => void) | null;
  onerror: ((event?: unknown) => void) | null;
  close(): void;
}

export interface StreamOptions {
  url: (since: number | null) => string;
  onEvent: (event: ActivityEvent) => void;
  onState: (state: StreamState) => void;
  /** The server's database is older than this client's memory of it: reload history from scratch. */
  onReset: () => void;
  create?: (url: string) => SocketLike;
  /** No message at all (not even a heartbeat) for this long means the link is dead. */
  silenceMs?: number;
  backoffMs?: (attempt: number) => number;
}

export const defaultBackoff = (attempt: number): number => Math.min(15000, 1000 * 2 ** attempt);

export function wsUrl(since: number | null, loc: Pick<Location, "protocol" | "host"> = window.location): string {
  const scheme = loc.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${loc.host}/ws/activity${since === null ? "" : `?since=${since}`}`;
}

/**
 * Follows /ws/activity. After any drop it reconnects with `since=<last sequence number seen>`, so
 * the server replays exactly what was missed. Events at or below the cursor are ignored, so a replay
 * can never show an event twice. Nothing is ever invented to fill a gap.
 */
export class ActivityStream {
  /** Messages that could not be understood and were skipped. */
  ignored = 0;
  private socket: SocketLike | null = null;
  private cursor: number | null;
  private attempt = 0;
  private stopped = true;
  private hadHello = false;
  private retry: ReturnType<typeof setTimeout> | null = null;
  private watchdog: ReturnType<typeof setTimeout> | null = null;

  constructor(
    private readonly opts: StreamOptions,
    startAfter: number | null = null,
  ) {
    this.cursor = startAfter;
  }

  get lastSeq(): number | null {
    return this.cursor;
  }

  start(): void {
    if (!this.stopped) return;
    this.stopped = false;
    this.connect();
  }

  stop(): void {
    this.stopped = true;
    if (this.retry) clearTimeout(this.retry);
    if (this.watchdog) clearTimeout(this.watchdog);
    this.retry = this.watchdog = null;
    this.release();
    this.opts.onState("stopped");
  }

  private connect(): void {
    this.opts.onState(this.hadHello ? "reconnecting" : "connecting");
    const make = this.opts.create ?? ((url: string) => new WebSocket(url) as unknown as SocketLike);
    const socket = make(this.opts.url(this.cursor));
    this.socket = socket;
    socket.onmessage = (event) => this.message(event.data);
    socket.onclose = () => this.dropped(socket);
    socket.onerror = () => undefined; // a close event always follows
    this.arm(socket);
  }

  private arm(socket: SocketLike | null): void {
    if (this.watchdog) clearTimeout(this.watchdog);
    this.watchdog = setTimeout(() => this.dropped(socket), this.opts.silenceMs ?? 45000);
  }

  private message(raw: unknown): void {
    this.arm(this.socket);
    let parsed: unknown;
    try {
      parsed = JSON.parse(String(raw));
    } catch {
      this.ignored++;
      return;
    }
    if (typeof parsed !== "object" || parsed === null) {
      this.ignored++;
      return;
    }
    const m = parsed as Record<string, unknown>;
    if (m.kind === "hello") this.hello(m);
    else if (m.kind === "event") this.event(m.event);
    else if (m.kind !== "heartbeat") this.ignored++;
  }

  private hello(m: Record<string, unknown>): void {
    this.attempt = 0;
    this.hadHello = true;
    if (m.cursor_reset === true) {
      this.cursor = typeof m.resume_from === "number" ? m.resume_from : null;
      this.opts.onReset();
    }
    this.opts.onState("live");
  }

  private event(raw: unknown): void {
    let event: ActivityEvent;
    try {
      event = parseEvent(raw);
    } catch {
      this.ignored++;
      return;
    }
    if (this.cursor !== null && event.seq <= this.cursor) return;
    this.cursor = event.seq;
    this.opts.onEvent(event);
  }

  private release(): void {
    const socket = this.socket;
    this.socket = null;
    if (!socket) return;
    socket.onmessage = socket.onclose = socket.onerror = socket.onopen = null;
    try {
      socket.close();
    } catch {
      // already closed
    }
  }

  private dropped(socket: SocketLike | null): void {
    if (this.stopped || socket !== this.socket) return;
    if (this.watchdog) clearTimeout(this.watchdog);
    this.watchdog = null;
    this.release();
    this.opts.onState("reconnecting");
    const delay = (this.opts.backoffMs ?? defaultBackoff)(this.attempt++);
    this.retry = setTimeout(() => {
      this.retry = null;
      if (!this.stopped) this.connect();
    }, delay);
  }
}
