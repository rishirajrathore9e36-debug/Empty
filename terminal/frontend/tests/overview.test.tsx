import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { boot, bootUnreachable, enterToken, tile } from "./app";
import { realHealth, realTick } from "./fixtures";
import { healthyRoutes } from "./helpers";

describe("Overview with a working backend", () => {
  it("shows the execution mode and the safety state the backend reported", async () => {
    boot("/");
    const execution = tile("Execution");
    await execution.findByText("paper");
    expect(execution.getByText("Orders go to the simulated paper venue after risk approval.")).toBeTruthy();
    expect(execution.getByText("Kill switch released")).toBeTruthy();
    expect(execution.getByText("Live trading is off on this server.")).toBeTruthy();
  });

  it("shows the broker connection, the market data state and the broker clock", async () => {
    boot("/");
    const broker = tile("Broker connection");
    await broker.findByText("Connected");
    expect(broker.getByText("MT5 bridge reachable and MT5 connected to the broker")).toBeTruthy();
    expect(broker.getByText("demo account on VTMarkets-Demo, login ****0000")).toBeTruthy();
    const market = tile("Market data");
    await market.findByText("ticks are fresh");
    expect(market.getByText("Broker clock UTC+02:00, measured from live ticks.")).toBeTruthy();
  });

  it("lists what still blocks trading, in the backend's words", async () => {
    boot("/");
    const readiness = tile("Trading readiness");
    await readiness.findByText("Not ready");
    expect(readiness.getByText("execution: not built yet (Stage 10)")).toBeTruthy();
    expect(readiness.getByText("Macro data: not configured. Agent: not configured.")).toBeTruthy();
  });

  it("shows the live price with its age", async () => {
    boot("/");
    const price = tile("Price");
    await price.findByText("3762.9");
    expect(price.getByText("3763.17")).toBeTruthy();
    expect(price.getByText("0.27")).toBeTruthy();
    expect(price.getByText("live, 0.5 s old")).toBeTruthy();
  });

  it("marks every performance figure as not available, with no number in sight", async () => {
    boot("/");
    await screen.findByText("3762.9");
    const performance = tile("Performance");
    const notes = performance.getAllByRole("note");
    expect(notes).toHaveLength(7);
    for (const note of notes) expect(note.textContent).toContain("Not available");
    const text = notes.map((n) => n.textContent ?? "");
    expect(text.filter((t) => t.includes("Needs the trade journal (Stage 11).")).length).toBe(3);
    expect(text.filter((t) => t.includes("Needs paper or live execution (Stage 10).")).length).toBe(4);
    expect(performance.getByText("Win rate")).toBeTruthy();
    expect(performance.getByText("Daily P&L")).toBeTruthy();
    expect(performance.queryByText(/[$%]/)).toBeNull();
  });

  it("lists the stored events, newest first, and opens the logs when one is clicked", async () => {
    boot("/");
    const list = await screen.findByRole("list", { name: "Recent events" });
    const rows = within(list).getAllByRole("button");
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining("MT5 bridge disconnected"),
      expect.stringContaining("Mode changed to paper"),
      expect.stringContaining("Broker clock offset measured"),
      expect.stringContaining("Backend started"),
    ]);
    fireEvent.click(rows[0] as HTMLElement);
    expect(await screen.findByRole("heading", { name: "System logs" })).toBeTruthy();
  });
});

describe("Overview when the account needs the admin token", () => {
  it("does not ask the backend for the account until a token has been entered", async () => {
    const backend = boot("/");
    expect(tile("Account").getByText(/Reading the account needs the admin token/)).toBeTruthy();
    await screen.findByText("3762.9");
    expect(backend.calls.some((c) => c.path === "/api/market/account")).toBe(false);
  });

  it("shows the account once it is entered, and sends the token only as a header", async () => {
    const backend = boot("/");
    await screen.findByText("3762.9");
    await enterToken("s3cret-token", "/");
    const account = tile("Account");
    await account.findByText("Balance");
    expect(account.getByText(/10.?000.00/)).toBeTruthy();
    expect(account.getByText("demo account on VTMarkets-Demo, login ****0000")).toBeTruthy();
    const request = backend.calls.find((c) => c.path === "/api/market/account");
    expect(request?.headers["X-Admin-Token"]).toBe("s3cret-token");
    expect(backend.calls.every((c) => !c.path.includes("s3cret-token"))).toBe(true);
  });

  it("shows the backend's refusal, not a blank balance, when the token is wrong", async () => {
    boot("/", healthyRoutes({ "GET /api/market/account": () => ({ status: 401, body: { detail: "invalid or missing X-Admin-Token" } }) }));
    await screen.findByText("3762.9");
    await enterToken("wrong", "/");
    expect(await tile("Account").findByText("invalid or missing X-Admin-Token")).toBeTruthy();
    expect(tile("Account").queryByText("Balance")).toBeNull();
  });
});

describe("Overview when the data is missing or wrong", () => {
  it("says the backend is unreachable and shows no price at all", async () => {
    bootUnreachable("/");
    expect(await screen.findByText(/Nothing below can be trusted until it is back/)).toBeTruthy();
    expect(screen.getByText("Backend: unreachable")).toBeTruthy();
    expect(screen.getByText("Mode: unknown")).toBeTruthy();
    expect(tile("Price").getByText("No live price")).toBeTruthy();
    expect(tile("Execution").getByRole("alert").textContent).toContain("Cannot reach the Gold Terminal backend");
    expect(document.body.textContent).not.toMatch(/\d{4}\.\d/);
    expect(tile("Performance").getAllByRole("note")).toHaveLength(7);
  });

  it("refuses a reply of the wrong shape and says so, instead of showing a number from it", async () => {
    boot("/", healthyRoutes({ "GET /api/market/tick": () => ({ body: { ...realTick, bid: "3762.9" } }) }));
    const price = tile("Price");
    expect(await price.findByText(/Unexpected reply from \/api\/market\/tick: tick\.bid/)).toBeTruthy();
    expect(price.getByText("No live price")).toBeTruthy();
    expect(price.queryByText("3762.9")).toBeNull();
  });

  it("shows the reason and the last known price, labelled as such, when there is no live tick", async () => {
    boot(
      "/",
      healthyRoutes({ "GET /api/market/tick": () => ({ status: 503, body: { state: "no_data", detail: "MT5 has no tick for XAUUSD-VIP yet." } }) }),
    );
    const price = tile("Price");
    expect(await price.findByText("MT5 has no tick for XAUUSD-VIP yet.")).toBeTruthy();
    expect(price.getByText("No live price")).toBeTruthy();
    expect(price.getByText("Last known: bid 3764.38, ask 3764.65, 5.1 s old.")).toBeTruthy();
    expect(price.queryByText("Bid")).toBeNull();
  });

  it("fades the price and says so when the tick is stale", async () => {
    boot(
      "/",
      healthyRoutes({ "GET /api/market/tick": () => ({ body: { ...realTick, freshness: "stale", usable: false, age_seconds: 12.34 } }) }),
    );
    const price = tile("Price");
    const bid = await price.findByText("3762.9");
    expect(price.getByText("stale, 12.3 s old")).toBeTruthy();
    expect(bid.style.opacity).toBe("0.38");
    await waitFor(() => expect(price.queryByText("live, 12.3 s old")).toBeNull());
  });

  it("shows a fresh tick at full strength", async () => {
    boot("/");
    const bid = await tile("Price").findByText("3762.9");
    expect(bid.style.opacity).toBe("1");
  });

  it("shows a broker that is not connected as a problem, not as connected", async () => {
    const health = {
      ...realHealth,
      broker: { status: "unavailable", detail: "The MT5 bridge cannot be reached.", account_kind: null, server: null },
      trading_ready: { ready: false, blockers: ["broker: The MT5 bridge cannot be reached."] },
    };
    boot("/", healthyRoutes({ "GET /api/health": () => ({ body: health }) }));
    const broker = tile("Broker connection");
    expect(await broker.findByText("unavailable")).toBeTruthy();
    expect(broker.queryByText("Connected")).toBeNull();
    expect(screen.getByText("Broker: unavailable")).toBeTruthy();
  });
});
