import { createContext, useContext, useEffect, type ReactNode } from "react";
import { api } from "../api/endpoints";
import type { Health, MarketStatus, SafetyStatus, Tick } from "../api/types";
import { useActivity } from "./Activity";
import { usePoller, type Polled } from "./poller";

interface LiveValue {
  health: Polled<Health>;
  safety: Polled<SafetyStatus>;
  status: Polled<MarketStatus>;
  tick: Polled<Tick>;
}

const idle = <T,>(): Polled<T> => ({ data: null, error: null, updatedAt: null, refresh: () => undefined });
const Ctx = createContext<LiveValue>({ health: idle(), safety: idle(), status: idle(), tick: idle() });

/** The state every page needs: health, safety, broker connection and the latest tick. */
export function LiveProvider({ children }: { children: ReactNode }) {
  const health = usePoller(api.health, 5000);
  const safety = usePoller(api.safety, 4000);
  const status = usePoller(api.marketStatus, 4000);
  const tick = usePoller(api.tick, 1500);
  const { events } = useActivity();
  const newest = events[0];

  // A safety or market event means the state just changed: look again now instead of waiting for the next poll.
  useEffect(() => {
    if (!newest) return;
    if (newest.type.startsWith("safety.")) {
      safety.refresh();
      health.refresh();
    } else if (newest.type.startsWith("marketdata.")) {
      status.refresh();
      health.refresh();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [newest?.seq]);

  return <Ctx.Provider value={{ health, safety, status, tick }}>{children}</Ctx.Provider>;
}

export const useLive = (): LiveValue => useContext(Ctx);
