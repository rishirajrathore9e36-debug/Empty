import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "../api/endpoints";
import type { ActivityEvent } from "../api/types";
import { ActivityStream, wsUrl, type StreamState } from "../lib/activityStream";
import { mergeEvents } from "../lib/events";

const HISTORY = 300;
const KEEP = 1000;

interface ActivityValue {
  /** Newest first. */
  events: ActivityEvent[];
  stream: StreamState;
  historyError: string | null;
}

const Ctx = createContext<ActivityValue>({ events: [], stream: "connecting", historyError: null });

/**
 * One shared connection to the backend's activity log: the newest stored events over HTTP first, then
 * /ws/activity from that point on. Every event shown here is a row in the backend's event table.
 */
export function ActivityProvider({ children }: { children: ReactNode }) {
  const [events, setEvents] = useState<ActivityEvent[]>([]);
  const [stream, setStream] = useState<StreamState>("connecting");
  const [historyError, setHistoryError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let live: ActivityStream | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const add = (more: ActivityEvent[]) => setEvents((previous) => mergeEvents(previous, more, KEEP));

    const begin = async (): Promise<void> => {
      try {
        const history = await api.events(HISTORY);
        if (cancelled) return;
        setHistoryError(null);
        add(history.events);
        live = new ActivityStream(
          {
            url: wsUrl,
            onEvent: (event) => add([event]),
            onState: (state) => {
              if (!cancelled) setStream(state);
            },
            onReset: () => {
              setEvents([]);
              api
                .events(HISTORY)
                .then((fresh) => {
                  if (!cancelled) add(fresh.events);
                })
                .catch(() => undefined);
            },
          },
          history.last_seq,
        );
        live.start();
      } catch (error) {
        if (cancelled) return;
        setHistoryError(error instanceof Error ? error.message : String(error));
        timer = setTimeout(begin, 3000);
      }
    };

    void begin();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
      live?.stop();
    };
  }, []);

  const value = useMemo(() => ({ events, stream, historyError }), [events, stream, historyError]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useActivity = (): ActivityValue => useContext(Ctx);
