import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ApiError } from "../src/api/http";
import { usePoller } from "../src/state/poller";

const FAST = 80;

// The poller moves on every FAST ms, so check often enough not to miss a state that is only shown once.
const until = (check: () => void, options: { timeout?: number } = {}) => waitFor(check, { interval: 5, timeout: 2000, ...options });

function hidden(value: boolean) {
  Object.defineProperty(document, "hidden", { configurable: true, get: () => value });
}
afterEach(() => hidden(false));

describe("usePoller", () => {
  it("starts at once and keeps asking at the interval", async () => {
    let n = 0;
    const { result } = renderHook(() => usePoller(async () => ++n, FAST));
    expect(result.current.data).toBeNull();
    await until(() => expect(result.current.data).toBe(1));
    await until(() => expect(result.current.data).toBeGreaterThan(2));
    expect(result.current.error).toBeNull();
    expect(result.current.updatedAt).not.toBeNull();
  });

  it("clears the data after a failed call, so an old value cannot pass for a current one", async () => {
    let n = 0;
    const fetcher = async () => {
      n += 1;
      if (n >= 2) throw new ApiError(503, "The MT5 bridge cannot be reached.");
      return "price";
    };
    const { result } = renderHook(() => usePoller(fetcher, FAST));
    await until(() => expect(result.current.data).toBe("price"));
    await until(() => expect(result.current.error?.message).toBe("The MT5 bridge cannot be reached."));
    expect(result.current.data).toBeNull();
  });

  it("keeps the data next to the error when keepData is set", async () => {
    let n = 0;
    const fetcher = async () => {
      n += 1;
      if (n >= 2) throw new ApiError(503, "gone");
      return "candles";
    };
    const { result } = renderHook(() => usePoller(fetcher, FAST, { keepData: true }));
    await until(() => expect(result.current.data).toBe("candles"));
    await until(() => expect(result.current.error?.message).toBe("gone"));
    expect(result.current.data).toBe("candles");
  });

  it("recovers by itself: a good call after a failed one clears the error", async () => {
    let n = 0;
    const fetcher = async () => {
      n += 1;
      if (n === 1) throw new ApiError(0, "Cannot reach the Gold Terminal backend.");
      return n;
    };
    const { result } = renderHook(() => usePoller(fetcher, FAST));
    await until(() => expect(result.current.error).not.toBeNull());
    await until(() => expect(result.current.data).toBeGreaterThan(1));
    expect(result.current.error).toBeNull();
  });

  it("wraps any other failure as an error with status 0, so one broken call cannot crash a page", async () => {
    const { result } = renderHook(() =>
      usePoller(async () => {
        throw new Error("boom");
      }, FAST),
    );
    await until(() => expect(result.current.error?.message).toBe("boom"));
    expect(result.current.error).toBeInstanceOf(ApiError);
    expect(result.current.error?.status).toBe(0);
  });

  it("never has two calls running at once, however slow the backend is", async () => {
    let running = 0;
    let peak = 0;
    let calls = 0;
    const slow = async () => {
      running += 1;
      calls += 1;
      peak = Math.max(peak, running);
      await new Promise((resolve) => setTimeout(resolve, 60));
      running -= 1;
      return calls;
    };
    renderHook(() => usePoller(slow, FAST));
    await until(() => expect(calls).toBeGreaterThanOrEqual(3), { timeout: 2000 });
    expect(peak).toBe(1);
  });

  it("stops asking while the tab is hidden and goes on when it is visible again", async () => {
    let calls = 0;
    const { result } = renderHook(() => usePoller(async () => ++calls, FAST));
    await until(() => expect(result.current.data).toBeGreaterThan(0));
    hidden(true);
    await new Promise((resolve) => setTimeout(resolve, 3 * FAST));
    const frozen = calls;
    await new Promise((resolve) => setTimeout(resolve, 6 * FAST));
    expect(calls).toBe(frozen);
    hidden(false);
    await until(() => expect(calls).toBeGreaterThan(frozen));
  });

  it("asks again at once when told to refresh", async () => {
    let calls = 0;
    const { result } = renderHook(() => usePoller(async () => ++calls, 60_000));
    await until(() => expect(result.current.data).toBe(1));
    act(() => result.current.refresh());
    await until(() => expect(result.current.data).toBe(2));
  });

  it("answers a refresh that arrives during a call with one more call, not a second one at the same time", async () => {
    let running = 0;
    let peak = 0;
    let calls = 0;
    const fetcher = async () => {
      running += 1;
      calls += 1;
      peak = Math.max(peak, running);
      await new Promise((resolve) => setTimeout(resolve, 40));
      running -= 1;
      return calls;
    };
    const { result } = renderHook(() => usePoller(fetcher, 60_000));
    act(() => result.current.refresh());
    act(() => result.current.refresh());
    await until(() => expect(calls).toBe(2), { timeout: 2000 });
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(peak).toBe(1);
    expect(calls).toBe(2);
  });

  it("clears its data and stops asking when it is turned off", async () => {
    let calls = 0;
    const { result, rerender } = renderHook(({ enabled }) => usePoller(async () => ++calls, FAST, { enabled }), { initialProps: { enabled: true } });
    await until(() => expect(result.current.data).toBeGreaterThan(0));
    rerender({ enabled: false });
    await until(() => expect(result.current.data).toBeNull());
    const frozen = calls;
    await new Promise((resolve) => setTimeout(resolve, 6 * FAST));
    expect(calls).toBe(frozen);
  });

  it("restarts at once when its key changes", async () => {
    const seen: string[] = [];
    const { result, rerender } = renderHook(
      ({ key }) =>
        usePoller(
          async () => {
            seen.push(key);
            return key;
          },
          60_000,
          { key },
        ),
      { initialProps: { key: "M1" } },
    );
    await until(() => expect(result.current.data).toBe("M1"));
    rerender({ key: "H1" });
    await until(() => expect(result.current.data).toBe("H1"));
    expect(seen).toEqual(["M1", "H1"]);
  });

  it("does not report a result that arrives after it was stopped", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { result, unmount } = renderHook(() =>
      usePoller(async () => {
        await gate;
        return "late";
      }, FAST),
    );
    unmount();
    release();
    await new Promise((resolve) => setTimeout(resolve, 3 * FAST));
    expect(result.current.data).toBeNull();
  });
});
