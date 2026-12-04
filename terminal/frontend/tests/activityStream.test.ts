import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ActivityStream, defaultBackoff, wsUrl } from "../src/lib/activityStream";
import { event } from "./fixtures";
import { FakeSocket } from "./helpers";

function setup(startAfter: number | null = null) {
  FakeSocket.reset();
  const got: number[] = [];
  const states: string[] = [];
  const resets = { n: 0 };
  const stream = new ActivityStream(
    {
      url: (since) => `ws://test/ws/activity${since === null ? "" : `?since=${since}`}`,
      onEvent: (e) => got.push(e.seq),
      onState: (s) => states.push(s),
      onReset: () => {
        resets.n++;
      },
      create: (url) => new FakeSocket(url),
      silenceMs: 1000,
      backoffMs: (attempt) => 100 * (attempt + 1),
    },
    startAfter,
  );
  return { stream, got, states, resets };
}

const hello = (extra: Record<string, unknown> = {}) => ({ kind: "hello", server_time: "x", last_seq: 0, resume_from: 0, cursor_reset: false, ...extra });
const ev = (seq: number) => ({ kind: "event", event: event(seq, "system.startup") });

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("ActivityStream", () => {
  it("asks for no replay when it knows nothing, and for everything after its cursor when it does", () => {
    setup(null).stream.start();
    expect(FakeSocket.last.url).toBe("ws://test/ws/activity");
    setup(41).stream.start();
    expect(FakeSocket.last.url).toBe("ws://test/ws/activity?since=41");
  });

  it("goes live on hello, delivers events in order, and ignores repeats and older events", () => {
    const { stream, got, states } = setup(10);
    stream.start();
    expect(states).toEqual(["connecting"]);
    FakeSocket.last.send(hello());
    expect(states).toEqual(["connecting", "live"]);
    for (const seq of [11, 12, 12, 9, 13]) FakeSocket.last.send(ev(seq));
    expect(got).toEqual([11, 12, 13]);
    expect(stream.lastSeq).toBe(13);
  });

  it("after a drop it reconnects with the last sequence number it saw", () => {
    const { stream, got, states } = setup(0);
    stream.start();
    FakeSocket.last.send(hello());
    FakeSocket.last.send(ev(1));
    FakeSocket.last.send(ev(2));
    const first = FakeSocket.last;
    first.drop();
    expect(states.at(-1)).toBe("reconnecting");
    expect(FakeSocket.instances).toHaveLength(1);
    vi.advanceTimersByTime(100);
    expect(FakeSocket.instances).toHaveLength(2);
    expect(FakeSocket.last.url).toBe("ws://test/ws/activity?since=2");
    FakeSocket.last.send(hello());
    FakeSocket.last.send(ev(2));
    FakeSocket.last.send(ev(3));
    expect(got).toEqual([1, 2, 3]);
    expect(states.at(-1)).toBe("live");
  });

  it("waits longer after each failed attempt and starts over after a hello", () => {
    const { stream } = setup(0);
    stream.start();
    FakeSocket.last.drop();
    vi.advanceTimersByTime(99);
    expect(FakeSocket.instances).toHaveLength(1);
    vi.advanceTimersByTime(1);
    expect(FakeSocket.instances).toHaveLength(2);
    FakeSocket.last.drop();
    vi.advanceTimersByTime(199);
    expect(FakeSocket.instances).toHaveLength(2);
    vi.advanceTimersByTime(1);
    expect(FakeSocket.instances).toHaveLength(3);
    FakeSocket.last.send(hello());
    FakeSocket.last.drop();
    vi.advanceTimersByTime(100);
    expect(FakeSocket.instances).toHaveLength(4);
  });

  it("treats a link that says nothing as dead, but not one that sends heartbeats", () => {
    const { stream } = setup(0);
    stream.start();
    FakeSocket.last.send(hello());
    for (let i = 0; i < 4; i++) {
      vi.advanceTimersByTime(700);
      FakeSocket.last.send({ kind: "heartbeat", server_time: "x", cursor: 0 });
    }
    expect(FakeSocket.instances).toHaveLength(1);
    vi.advanceTimersByTime(1000);
    expect(FakeSocket.last.closed || FakeSocket.instances[0]?.closed).toBe(true);
    vi.advanceTimersByTime(100);
    expect(FakeSocket.instances).toHaveLength(2);
  });

  it("reports a cursor reset and continues from the server's position", () => {
    const { stream, resets, got } = setup(500);
    stream.start();
    FakeSocket.last.send(hello({ cursor_reset: true, resume_from: 40, last_seq: 40 }));
    expect(resets.n).toBe(1);
    expect(stream.lastSeq).toBe(40);
    FakeSocket.last.send(ev(41));
    expect(got).toEqual([41]);
  });

  it("skips what it cannot understand and counts it", () => {
    const { stream, got } = setup(0);
    stream.start();
    FakeSocket.last.send(hello());
    FakeSocket.last.send("not json");
    FakeSocket.last.send(JSON.stringify([1, 2]));
    FakeSocket.last.send({ kind: "surprise" });
    FakeSocket.last.send({ kind: "event", event: { seq: "x" } });
    FakeSocket.last.send({ kind: "heartbeat" });
    FakeSocket.last.send(ev(1));
    expect(stream.ignored).toBe(4);
    expect(got).toEqual([1]);
  });

  it("stop ends it for good and ignores anything the old socket still says", () => {
    const { stream, got, states } = setup(0);
    stream.start();
    const socket = FakeSocket.last;
    socket.send(hello());
    stream.stop();
    expect(states.at(-1)).toBe("stopped");
    expect(socket.closed).toBe(true);
    socket.send(ev(1));
    socket.drop();
    vi.advanceTimersByTime(60000);
    expect(got).toEqual([]);
    expect(FakeSocket.instances).toHaveLength(1);
  });
});

describe("addresses and timing", () => {
  it("builds ws and wss addresses from the page's own address", () => {
    expect(wsUrl(null, { protocol: "http:", host: "127.0.0.1:8000" })).toBe("ws://127.0.0.1:8000/ws/activity");
    expect(wsUrl(7, { protocol: "https:", host: "terminal.local" })).toBe("wss://terminal.local/ws/activity?since=7");
  });

  it("backs off from one second up to fifteen", () => {
    expect([0, 1, 2, 3, 4, 5, 10].map(defaultBackoff)).toEqual([1000, 2000, 4000, 8000, 15000, 15000, 15000]);
  });
});
