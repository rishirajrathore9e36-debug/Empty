import { useState } from "react";
import { api } from "../api/endpoints";
import { useLive } from "../state/Live";

/**
 * Always visible. Engaging needs no token because it can only reduce risk: the server stops accepting
 * new orders at once. Releasing it needs the admin token and is done in Settings.
 */
export function KillSwitch() {
  const { safety } = useLive();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (safety.data?.kill_switch.engaged) {
    return (
      <a
        href="#/settings"
        className="border border-down bg-down/15 px-3 py-1.5 font-semibold text-down hover:bg-down/25"
        title="New orders are blocked. Release it in Settings (needs the admin token)."
      >
        Kill switch engaged. Release in Settings
      </a>
    );
  }

  const engage = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.engageKillSwitch("Engaged from the dashboard");
      safety.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex items-center gap-3">
      {error ? (
        <span role="alert" className="text-down">
          {error}
        </span>
      ) : null}
      <button
        type="button"
        onClick={engage}
        disabled={busy}
        title="Stops all new order submission immediately. Releasing it needs the admin token."
        className="cursor-pointer border border-down bg-down/15 px-3 py-1.5 font-semibold text-down hover:bg-down/25 disabled:cursor-wait disabled:opacity-50"
      >
        {busy ? "Engaging" : "Engage kill switch"}
      </button>
    </div>
  );
}
