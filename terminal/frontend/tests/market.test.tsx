import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { boot, enterToken, tile } from "./app";
import { candles, notConfiguredStatus, realTick } from "./fixtures";
import { MINUTES, healthyRoutes, timeframeOf } from "./helpers";

const chart = () => screen.getByTestId("price-chart");
const attr = (name: string) => chart().getAttribute(name);
const noTick = { status: 503, body: { state: "no_data", detail: "MT5 has no tick for XAUUSD-VIP yet." } };

describe("Live market: the chart", () => {
  it("draws the stored candles and describes the chart in words", async () => {
    boot("/market");
    await waitFor(() => expect(attr("data-bars")).toBe("5"));
    await waitFor(() => expect(chart().getAttribute("aria-label")).toBe("XAUUSD-VIP M1 candlestick chart, 5 candles, latest close 3765.00"));
    expect(screen.getByText(/^5 M1 candles stored\. Newest closed candle opened/)).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("passes the live bid to the chart", async () => {
    boot("/market");
    await waitFor(() => expect(attr("data-bid")).toBe("3762.9:live"));
  });

  it("marks the bid as not live when the tick is stale", async () => {
    boot("/market", healthyRoutes({ "GET /api/market/tick": () => ({ body: { ...realTick, freshness: "stale", usable: false, age_seconds: 40 } }) }));
    await waitFor(() => expect(attr("data-bid")).toBe("3762.9:not-live"));
  });

  it("draws no bid at all when there is no tick", async () => {
    boot("/market", healthyRoutes({ "GET /api/market/tick": () => noTick }));
    expect(await screen.findByText("MT5 has no tick for XAUUSD-VIP yet.")).toBeTruthy();
    expect(attr("data-bid")).toBe("none");
  });

  it("says why there is no chart when no candle has been stored yet", async () => {
    boot("/market", healthyRoutes({ "GET /api/market/candles": (call) => ({ body: candles(timeframeOf(call), []) }) }));
    expect(await screen.findByText(/No M1 candles are stored yet\./)).toBeTruthy();
    expect(screen.getByText("0 M1 candles stored.")).toBeTruthy();
    expect(attr("data-bars")).toBe("0");
  });

  it("shows the backend's own reason when the candles cannot be read", async () => {
    boot(
      "/market",
      healthyRoutes({
        "GET /api/market/candles": () => ({ status: 503, body: { state: "offset_unknown", detail: "The broker clock offset has not been measured yet." } }),
      }),
    );
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toBe("The broker clock offset has not been measured yet.");
    expect(screen.getByText("No candles loaded.")).toBeTruthy();
    expect(attr("data-bars")).toBe("0");
  });

  it("draws candles that rest on an assumed clock offset hollow, and says so", async () => {
    boot("/market", healthyRoutes({ "GET /api/market/candles": (call) => ({ body: candles(timeframeOf(call), MINUTES, "assumed") }) }));
    await waitFor(() => expect(attr("data-hollow")).toBe("5"));
    expect(screen.getByText(/5 older candles are drawn hollow: they pre-date the first live measurement of the broker's clock/)).toBeTruthy();
  });

  it("draws candles with an observed offset solid and says nothing about hollow ones", async () => {
    boot("/market");
    await waitFor(() => expect(attr("data-bars")).toBe("5"));
    expect(attr("data-hollow")).toBe("0");
    expect(screen.queryByText(/drawn hollow/)).toBeNull();
  });
});

describe("Live market: timeframes", () => {
  it("asks for the chosen timeframe and never draws the old candles under the new name", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const backend = boot(
      "/market",
      healthyRoutes({
        "GET /api/market/candles": async (call) => {
          const timeframe = timeframeOf(call);
          if (timeframe === "H1") await gate;
          return { body: candles(timeframe, MINUTES) };
        },
      }),
    );
    await waitFor(() => expect(attr("data-bars")).toBe("5"));
    fireEvent.click(screen.getByRole("button", { name: "H1" }));
    expect(screen.getByRole("button", { name: "H1" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: "M1" }).getAttribute("aria-pressed")).toBe("false");
    expect(await screen.findByText("Loading H1 candles.")).toBeTruthy();
    expect(attr("data-bars")).toBe("0");
    expect(attr("data-reset-key")).toBe("H1");
    release();
    await waitFor(() => expect(attr("data-bars")).toBe("5"));
    expect(chart().getAttribute("aria-label")).toContain("H1 candlestick chart");
    expect(backend.calls.some((c) => c.path === "/api/market/candles?timeframe=H1&limit=600")).toBe(true);
  });

  it("offers every timeframe the backend stores", () => {
    boot("/market");
    const names = ["M1", "M5", "M15", "M30", "H1", "H4", "D1"];
    for (const name of names) expect(screen.getByRole("button", { name })).toBeTruthy();
  });
});

describe("Live market: fetching history", () => {
  const synced = { body: { symbol: "XAUUSD-VIP", timeframe: "M1", received: 5, stored_new: 3, updated: 0, unchanged: 2, assumed_offset: 0, newest_candle_utc: null } };

  it("needs the admin token, and says so", () => {
    boot("/market");
    expect((screen.getByRole("button", { name: "Fetch M1 history" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Needs the admin token (Settings).")).toBeTruthy();
  });

  it("fetches with the token in a header and reports what was stored", async () => {
    const backend = boot("/market", healthyRoutes({ "POST /api/market/candles/sync": () => synced }));
    await enterToken("s3cret-token", "/market");
    fireEvent.click(await screen.findByRole("button", { name: "Fetch M1 history" }));
    expect(await screen.findByText("Stored 3 new M1 candles (5 received).")).toBeTruthy();
    const post = backend.calls.find((c) => c.method === "POST");
    expect(post?.path).toBe("/api/market/candles/sync");
    expect(post?.body).toEqual({ timeframe: "M1", count: 1000 });
    expect(post?.headers["X-Admin-Token"]).toBe("s3cret-token");
  });

  it("shows the backend's reason when fetching fails", async () => {
    boot(
      "/market",
      healthyRoutes({ "POST /api/market/candles/sync": () => ({ status: 503, body: { state: "bridge_unreachable", detail: "The MT5 bridge cannot be reached." } }) }),
    );
    await enterToken("tok", "/market");
    fireEvent.click(await screen.findByRole("button", { name: "Fetch M1 history" }));
    expect((await screen.findByRole("alert")).textContent).toBe("The MT5 bridge cannot be reached.");
  });
});

describe("Live market: the side panels", () => {
  it("shows the broker clock offset, and whether it was measured", async () => {
    boot("/market");
    const clock = tile("Broker clock");
    expect(await clock.findByText("UTC+02:00")).toBeTruthy();
    expect(clock.getByText("Measured from live ticks, confirmed recently.")).toBeTruthy();
  });

  it("says the offset is not measured when the backend has none", async () => {
    boot("/market", healthyRoutes({ "GET /api/market/status": () => ({ body: notConfiguredStatus }) }));
    await screen.findByRole("heading", { level: 1, name: "XAUUSD" });
    expect(tile("Broker clock").getByText(/Not measured yet/)).toBeTruthy();
  });

  it("shows the symbol specification the broker reported", async () => {
    boot("/market");
    const symbol = tile("Symbol");
    await symbol.findByText("Digits");
    const value = (label: string) => symbol.getByText(label).nextElementSibling?.textContent;
    expect(value("Digits")).toBe("2");
    expect(value("Contract size")).toBe("100");
    expect(value("Minimum volume")).toBe("0.01");
    expect(value("Stops level")).toBe("0");
  });

  it("does not invent a specification when the broker does not report one", async () => {
    boot("/market", healthyRoutes({ "GET /api/market/symbol": () => ({ body: { symbol: "XAUUSD-VIP" } }) }));
    const symbol = tile("Symbol");
    await symbol.findByText("Digits");
    expect(symbol.getByText("Digits").nextElementSibling?.textContent).toBe("Not reported");
    expect(symbol.getByText("Contract size").nextElementSibling?.textContent).toBe("Not reported");
  });

  it("lists what is not on the chart yet, with the stage that builds each", () => {
    boot("/market");
    const notes = tile("Not on the chart yet").getAllByRole("note");
    expect(notes).toHaveLength(6);
    const text = notes.map((n) => n.textContent ?? "").join("|");
    expect(text).toContain("Needs the technical analysis engine (Stage 5).");
    expect(text).toContain("Needs the execution service (Stage 10).");
  });
});
