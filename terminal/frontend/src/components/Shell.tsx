import type { ReactNode } from "react";
import { PAGES } from "../pages/registry";
import { componentTone } from "../lib/status";
import { words } from "../lib/status";
import { useActivity } from "../state/Activity";
import { useLive } from "../state/Live";
import { KillSwitch } from "./KillSwitch";
import { Pill } from "./parts";

function StatusStrip() {
  const { health, safety, status } = useLive();
  const { stream } = useActivity();
  const h = health.data;
  const mode = safety.data;
  return (
    <ul className="flex flex-wrap items-center gap-x-6 gap-y-1" aria-label="System state">
      <li>
        {mode ? (
          <Pill tone={mode.live.mode_is_live_capable ? "warn" : "idle"} title={mode.mode_info.description}>
            Mode: {words(mode.mode)}
          </Pill>
        ) : (
          <Pill tone="idle">Mode: unknown</Pill>
        )}
      </li>
      {h ? (
        <>
          <li>
            <Pill tone={componentTone(h.broker.status)} title={h.broker.detail ?? undefined}>
              Broker: {h.broker.status === "ok" ? "connected" : words(h.broker.status)}
            </Pill>
          </li>
          <li>
            <Pill tone={componentTone(h.market_data.status)} title={h.market_data.detail ?? undefined}>
              Market data: {words(h.market_data.status)}
            </Pill>
          </li>
        </>
      ) : (
        <li>
          <Pill tone="bad" title={health.error?.message}>
            {health.error ? "Backend: unreachable" : "Backend: loading"}
          </Pill>
        </li>
      )}
      <li>
        <Pill tone={stream === "live" ? "ok" : stream === "stopped" ? "idle" : "warn"}>Activity stream: {stream}</Pill>
      </li>
      {status.data ? <li className="text-mute">{status.data.symbol}</li> : null}
    </ul>
  );
}

export function Shell({ route, children }: { route: string; children: ReactNode }) {
  const { health } = useLive();
  return (
    <div className="grid h-full grid-cols-[13.5rem_minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)] gap-px bg-line max-md:grid-cols-1 max-md:grid-rows-[auto_auto_minmax(0,1fr)]">
      <header className="col-span-2 flex flex-wrap items-center gap-x-8 gap-y-2 bg-panel px-4 py-2.5 max-md:col-span-1">
        <span className="font-semibold text-brass">Gold Terminal</span>
        <StatusStrip />
        <div className="ml-auto">
          <KillSwitch />
        </div>
      </header>
      <nav aria-label="Pages" className="overflow-y-auto bg-panel py-2 max-md:flex max-md:overflow-x-auto max-md:py-0">
        {PAGES.map((page) => {
          const active = page.path === route;
          return (
            <a
              key={page.id}
              href={`#${page.path}`}
              aria-current={active ? "page" : undefined}
              className={`flex items-baseline justify-between gap-2 border-l-2 px-4 py-1.5 whitespace-nowrap hover:bg-raised ${
                active ? "border-brass bg-raised text-text" : "border-transparent text-mute"
              }`}
            >
              <span>{page.label}</span>
              {page.stage !== null ? <span className="text-[11px] text-mute">Stage {page.stage}</span> : null}
            </a>
          );
        })}
      </nav>
      <main className="min-h-0 overflow-y-auto bg-ink">
        {health.error?.unreachable ? (
          <div role="alert" className="border-b border-down bg-down/10 px-4 py-2 text-down">
            {health.error.message} Nothing below can be trusted until it is back.
          </div>
        ) : null}
        {children}
      </main>
    </div>
  );
}
