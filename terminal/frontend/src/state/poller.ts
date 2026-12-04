import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../api/http";

export interface Snapshot<T> {
  data: T | null;
  error: ApiError | null;
  updatedAt: number | null;
}

export type Polled<T> = Snapshot<T> & { refresh: () => void };

export interface PollOptions {
  /** Poll only while true. Turning it off clears the data. */
  enabled?: boolean;
  /** Changing the key restarts polling at once (for example when the timeframe changes). */
  key?: string;
  /** After a failed call keep showing the previous data next to the error. Only for data that never changes once stored. */
  keepData?: boolean;
}

/**
 * Calls `fetcher` again `intervalMs` after the previous call finished, so a slow backend is never
 * flooded. After a failed call the data is cleared unless `keepData` is set: an old value must not
 * be shown as if it were current. Polling pauses while the browser tab is hidden.
 */
export function usePoller<T>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  intervalMs: number,
  options: PollOptions = {},
): Polled<T> {
  const enabled = options.enabled ?? true;
  const keepData = options.keepData ?? false;
  const [snap, setSnap] = useState<Snapshot<T>>({ data: null, error: null, updatedAt: null });
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const kick = useRef<() => void>(() => undefined);

  useEffect(() => {
    if (!enabled) {
      setSnap({ data: null, error: null, updatedAt: null });
      kick.current = () => undefined;
      return;
    }
    let stopped = false;
    let busy = false;
    let again = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();

    const schedule = () => {
      if (!stopped) timer = setTimeout(run, intervalMs);
    };
    const run = async (): Promise<void> => {
      if (busy) {
        again = true;
        return;
      }
      if (typeof document !== "undefined" && document.hidden) {
        schedule();
        return;
      }
      busy = true;
      try {
        const data = await fetcherRef.current(controller.signal);
        if (!stopped) setSnap({ data, error: null, updatedAt: Date.now() });
      } catch (caught) {
        if (!stopped && !controller.signal.aborted) {
          const error = caught instanceof ApiError ? caught : new ApiError(0, caught instanceof Error ? caught.message : String(caught));
          setSnap((previous) => ({ data: keepData ? previous.data : null, error, updatedAt: Date.now() }));
        }
      } finally {
        busy = false;
      }
      if (again) {
        again = false;
        void run();
      } else {
        schedule();
      }
    };
    kick.current = () => {
      if (timer) clearTimeout(timer);
      void run();
    };
    void run();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      controller.abort();
    };
  }, [intervalMs, enabled, keepData, options.key]);

  const refresh = useCallback(() => kick.current(), []);
  return { ...snap, refresh };
}
