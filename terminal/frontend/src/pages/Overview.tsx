import { api } from "../api/endpoints";
import { EventLine } from "../components/EventLine";
import { NoData, Pill, Row, Tile, Unavailable } from "../components/parts";
import { PriceReadout } from "../components/PriceReadout";
import { fmtClock, fmtMoney, fmtOffset } from "../lib/format";
import { componentTone, words } from "../lib/status";
import { useActivity } from "../state/Activity";
import { useLive } from "../state/Live";
import { usePoller } from "../state/poller";
import { useAdminToken } from "../state/Token";

const money = (value: number | null, currency: string | null) => (value === null ? "Not reported" : fmtMoney(value, currency));

const PERFORMANCE: { what: string; stage: number; needs: string }[] = [
  { what: "Daily P&L", stage: 10, needs: "paper or live execution" },
  { what: "Weekly P&L", stage: 10, needs: "paper or live execution" },
  { what: "Monthly P&L", stage: 10, needs: "paper or live execution" },
  { what: "Open trades", stage: 10, needs: "paper or live execution" },
  { what: "Win rate", stage: 11, needs: "the trade journal" },
  { what: "Profit factor", stage: 11, needs: "the trade journal" },
  { what: "Maximum drawdown", stage: 11, needs: "the trade journal" },
];

function AccountTile() {
  const { token } = useAdminToken();
  const account = usePoller((signal) => api.account(token, signal), 10000, { enabled: token !== "", key: token });
  const a = account.data;
  return (
    <Tile title="Account">
      {token === "" ? (
        <p className="text-mute">
          Reading the account needs the admin token. Enter it in <a className="text-brass underline" href="#/settings">Settings</a>.
        </p>
      ) : a ? (
        <>
          <dl>
            <Row label="Balance">{money(a.balance, a.currency)}</Row>
            <Row label="Equity">{money(a.equity, a.currency)}</Row>
            <Row label="Free margin">{money(a.margin_free, a.currency)}</Row>
            <Row label="Used margin">{money(a.margin, a.currency)}</Row>
          </dl>
          <p className="mt-3 text-mute">
            {a.kind} account{a.server ? ` on ${a.server}` : ""}
            {a.login_masked ? `, login ${a.login_masked}` : ""}
          </p>
        </>
      ) : (
        <NoData error={account.error} what="the account" />
      )}
    </Tile>
  );
}

export function Overview() {
  const { health, safety, status, tick } = useLive();
  const { events } = useActivity();
  const h = health.data;
  const mode = safety.data;
  const offset = status.data?.server_time;
  return (
    <div className="grid gap-px bg-line">
      <div className="grid gap-px md:grid-cols-2 xl:grid-cols-4">
        <Tile title="Execution">
          {mode ? (
            <>
              <p className="text-[18px] font-medium">{words(mode.mode)}</p>
              <p className="mt-1 text-mute">{mode.mode_info.description}</p>
              <p className="mt-3">
                <Pill tone={mode.kill_switch.engaged ? "bad" : "ok"}>
                  {mode.kill_switch.engaged ? "Kill switch engaged" : "Kill switch released"}
                </Pill>
              </p>
              <p className="mt-1 text-mute">
                {mode.live.armed
                  ? "Live trading is armed."
                  : mode.live.allowed_by_server
                    ? "Live trading is allowed by the server and not armed."
                    : "Live trading is off on this server."}
              </p>
            </>
          ) : (
            <NoData error={safety.error} what="the execution mode" />
          )}
        </Tile>
        <Tile title="Broker connection">
          {h ? (
            <>
              <Pill tone={componentTone(h.broker.status)}>{h.broker.status === "ok" ? "Connected" : words(h.broker.status)}</Pill>
              {h.broker.detail ? <p className="mt-2 text-mute">{h.broker.detail}</p> : null}
              {status.data?.account ? (
                <p className="mt-2">
                  {status.data.account.kind} account
                  {status.data.account.server ? ` on ${status.data.account.server}` : ""}
                  {status.data.account.login_masked ? `, login ${status.data.account.login_masked}` : ""}
                </p>
              ) : null}
            </>
          ) : (
            <NoData error={health.error} what="the broker connection" />
          )}
        </Tile>
        <Tile title="Market data">
          {h ? (
            <>
              <Pill tone={componentTone(h.market_data.status)}>{words(h.market_data.status)}</Pill>
              {h.market_data.detail ? <p className="mt-2 text-mute">{h.market_data.detail}</p> : null}
              {offset && offset.offset_seconds !== null ? (
                <p className="mt-2">
                  Broker clock {fmtOffset(offset.offset_seconds)},{" "}
                  {offset.source === "observed" ? "measured from live ticks" : offset.source === "assumed" ? "assumed, not measured" : offset.source}.
                </p>
              ) : null}
            </>
          ) : (
            <NoData error={health.error} what="market data status" />
          )}
        </Tile>
        <Tile title="Trading readiness">
          {h ? (
            <>
              <Pill tone={h.trading_ready.ready ? "ok" : "idle"}>{h.trading_ready.ready ? "Ready" : "Not ready"}</Pill>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-mute">
                {h.trading_ready.blockers.map((b) => (
                  <li key={b}>{b}</li>
                ))}
              </ul>
              <p className="mt-2 text-mute">Macro data: {words(h.macro.status)}. Agent: {words(h.agent.status)}.</p>
            </>
          ) : (
            <NoData error={health.error} what="readiness" />
          )}
        </Tile>
      </div>

      <div className="grid gap-px md:grid-cols-2">
        <Tile title="Price" aside={<a className="text-brass underline" href="#/market">Open live market</a>}>
          <PriceReadout tick={tick} known={status.data?.last_known_tick ?? null} digits={null} />
        </Tile>
        <AccountTile />
      </div>

      <Tile title="Performance">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {PERFORMANCE.map((p) => (
            <Unavailable key={p.what} what={p.what} stage={p.stage} needs={p.needs} />
          ))}
        </div>
      </Tile>

      <Tile title="Recent activity" aside={<a className="text-brass underline" href="#/logs">All logs</a>}>
        {events.length === 0 ? (
          <p className="text-mute">No events yet.</p>
        ) : (
          <ul aria-label="Recent events">
            {events.slice(0, 10).map((event) => (
              <EventLine key={event.seq} event={event} open={false} onToggle={() => { window.location.hash = "#/logs"; }} />
            ))}
          </ul>
        )}
        {events[0] ? <p className="mt-2 text-mute">Newest event at {fmtClock(events[0].ts)}.</p> : null}
      </Tile>
    </div>
  );
}
