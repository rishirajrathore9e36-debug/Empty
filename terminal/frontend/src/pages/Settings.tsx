import { useState } from "react";
import { api } from "../api/endpoints";
import { NoData, Pill, Row, Tile, Unavailable } from "../components/parts";
import { fmtClock } from "../lib/format";
import { words } from "../lib/status";
import { useLive } from "../state/Live";
import { useAdminToken } from "../state/Token";

/** Modes the dashboard may select. The two live-capable modes are deliberately not selectable here. */
const SAFE_MODES = ["analysis_only", "signal_only", "paper"] as const;
const LIVE_MODES = ["manual_approval", "automated_live"] as const;

const LATER: { what: string; stage: number | null; needs: string }[] = [
  { what: "Claude API", stage: 7, needs: "the Claude agent" },
  { what: "Trading instruments", stage: null, needs: "support for more than one symbol" },
  { what: "Strategy settings", stage: 8, needs: "the strategy engine" },
  { what: "Risk settings", stage: 9, needs: "the independent risk engine" },
  { what: "Notifications", stage: null, needs: "a notification service" },
  { what: "Agent permissions", stage: 7, needs: "the Claude agent" },
];

type Outcome = { message: string; failed: boolean } | null;

function Result({ outcome }: { outcome: Outcome }) {
  if (!outcome) return null;
  return (
    <p role={outcome.failed ? "alert" : "status"} className={`mt-2 ${outcome.failed ? "text-down" : "text-mute"}`}>
      {outcome.message}
    </p>
  );
}

const button = "cursor-pointer border border-line px-3 py-1.5 hover:border-brass disabled:cursor-not-allowed disabled:opacity-50";

export function Settings() {
  const { safety, status, health } = useLive();
  const { token, setToken } = useAdminToken();
  const [modeResult, setModeResult] = useState<Outcome>(null);
  const [reason, setReason] = useState("");
  const [releaseResult, setReleaseResult] = useState<Outcome>(null);
  const [busy, setBusy] = useState(false);
  const s = safety.data;

  const changeMode = async (mode: string) => {
    setBusy(true);
    setModeResult(null);
    try {
      const next = await api.setMode(token, mode);
      safety.refresh();
      setModeResult({ message: `Mode is now ${words(next.mode)}.`, failed: false });
    } catch (caught) {
      setModeResult({ message: caught instanceof Error ? caught.message : String(caught), failed: true });
    } finally {
      setBusy(false);
    }
  };

  const release = async () => {
    setBusy(true);
    setReleaseResult(null);
    try {
      await api.releaseKillSwitch(token, reason.trim());
      safety.refresh();
      setReason("");
      setReleaseResult({ message: "Kill switch released. The mode was reset to the server's default.", failed: false });
    } catch (caught) {
      setReleaseResult({ message: caught instanceof Error ? caught.message : String(caught), failed: true });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid gap-px bg-line">
      <h1 className="bg-panel px-4 pt-4 text-[15px] font-semibold">Settings</h1>

      <Tile title="Admin token">
        <p className="max-w-prose text-mute">
          Changing the mode, releasing the kill switch, reading the account and fetching history need the server's admin token. It is kept in
          this tab's memory only: reloading or closing the tab forgets it.
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-mute">
            Token
            <input
              type="password"
              autoComplete="off"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              className="w-72 border border-line bg-ink px-2 py-1 text-text"
            />
          </label>
          <button type="button" className={button} disabled={token === ""} onClick={() => setToken("")}>
            Forget token
          </button>
        </div>
      </Tile>

      <Tile title="Execution mode">
        {s ? (
          <>
            <p className="text-[18px] font-medium">{words(s.mode)}</p>
            <p className="mt-1 max-w-prose text-mute">{s.mode_info.description}</p>
            <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Choose a mode">
              {SAFE_MODES.map((mode) => (
                <button
                  key={mode}
                  type="button"
                  className={button}
                  disabled={token === "" || busy || s.mode === mode}
                  aria-pressed={s.mode === mode}
                  onClick={() => changeMode(mode)}
                >
                  {words(mode)}
                </button>
              ))}
              {LIVE_MODES.map((mode) => (
                <button
                  key={mode}
                  type="button"
                  disabled
                  className="cursor-not-allowed border border-dashed border-line px-3 py-1.5 text-mute"
                  title="Not selectable from the dashboard."
                >
                  {words(mode)}
                </button>
              ))}
            </div>
            {token === "" ? <p className="mt-2 text-mute">Enter the admin token above to change the mode.</p> : null}
            <p className="mt-3 max-w-prose text-mute">
              The two live modes cannot be selected here. Live trading needs the server started with GT_ALLOW_LIVE, an armed session confirmed with a
              code printed on the server, and the execution service (Stages 10 and 12). This server: live trading is{" "}
              {s.live.allowed_by_server ? "allowed" : "off"}, real accounts are {s.live.real_account_allowed ? "allowed" : "refused"}.
            </p>
            <Result outcome={modeResult} />
          </>
        ) : (
          <NoData error={safety.error} what="the execution mode" />
        )}
      </Tile>

      <Tile title="Kill switch">
        {s ? (
          s.kill_switch.engaged ? (
            <>
              <Pill tone="bad">Engaged</Pill>
              <p className="mt-2 text-mute">
                {s.kill_switch.reason ?? "No reason recorded"}
                {s.kill_switch.by ? `, by ${s.kill_switch.by}` : ""}
                {s.kill_switch.since ? `, since ${fmtClock(s.kill_switch.since)}` : ""}.
              </p>
              <div className="mt-3 flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2 text-mute">
                  Reason for releasing
                  <input
                    type="text"
                    value={reason}
                    maxLength={500}
                    onChange={(e) => setReason(e.target.value)}
                    className="w-80 border border-line bg-ink px-2 py-1 text-text"
                  />
                </label>
                <button type="button" className={button} disabled={token === "" || reason.trim() === "" || busy} onClick={release}>
                  Release kill switch
                </button>
              </div>
              {token === "" ? <p className="mt-2 text-mute">Releasing needs the admin token above.</p> : null}
              <Result outcome={releaseResult} />
            </>
          ) : (
            <>
              <Pill tone="ok">Released</Pill>
              <p className="mt-2 text-mute">The button at the top right engages it. Engaging needs no token and stops new orders at once.</p>
              <Result outcome={releaseResult} />
            </>
          )
        ) : (
          <NoData error={safety.error} what="the kill switch" />
        )}
      </Tile>

      <Tile title="Connections">
        <p className="max-w-prose text-mute">
          The broker bridge, the symbol and the market data timing are set with environment variables on the server (GT_BRIDGE_URL,
          GT_BRIDGE_READ_KEY, GT_SYMBOL and the GT_TICK, GT_MARKET and GT_CANDLE settings). They are shown here, not edited.
        </p>
        {status.data ? (
          <dl className="mt-3 max-w-md">
            <Row label="Symbol">{status.data.symbol}</Row>
            <Row label="Bridge state">{words(status.data.state)}</Row>
            <Row label="Bridge version">{status.data.bridge?.bridge_version ?? "Not connected"}</Row>
            <Row label="Bridge is read only">{status.data.bridge ? (status.data.bridge.read_only ? "Yes" : "No") : "Not connected"}</Row>
            <Row label="Account">{status.data.account ? `${status.data.account.kind}, ${status.data.account.server ?? "unknown server"}` : "Not connected"}</Row>
            <Row label="Backend version">{health.data?.version ?? "Unknown"}</Row>
          </dl>
        ) : (
          <div className="mt-3">
            <NoData error={status.error} what="the connection state" />
          </div>
        )}
      </Tile>

      <Tile title="Not configurable yet">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {LATER.map((item) => (
            <Unavailable key={item.what} what={item.what} stage={item.stage} needs={item.needs} />
          ))}
        </div>
      </Tile>

      <Tile title="About">
        <p className="max-w-prose text-mute">
          Gold Terminal is built on the day-trader-skill tools by Jake Schincariol (MIT licence). Nothing here is investment advice.
        </p>
        <p className="mt-3 max-w-prose text-mute">
          TradingView Lightweight Charts™. Copyright (c) 2025 TradingView, Inc.{" "}
          <a className="text-brass underline" href="https://www.tradingview.com/" target="_blank" rel="noreferrer noopener">
            https://www.tradingview.com/
          </a>
          . Licensed under Apache-2.0. The licences of the other bundled libraries are in{" "}
          <a className="text-brass underline" href="/THIRD-PARTY-NOTICES.txt" target="_blank" rel="noreferrer noopener">
            THIRD-PARTY-NOTICES.txt
          </a>
          .
        </p>
      </Tile>
    </div>
  );
}
