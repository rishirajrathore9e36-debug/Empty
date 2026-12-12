import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { fmtLocalDateTime } from "../src/lib/format";
import replies from "./analysisReplies.json";
import { boot, enterToken, tile } from "./app";
import { candles, notConfiguredStatus, realTick } from "./fixtures";
import { MINUTES, RECORDED_TIMES, healthyRoutes, timeframeOf, type Call, type Route } from "./helpers";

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

  it("says what is not drawn on the chart and where to read it, and what waits for the execution service", () => {
    boot("/market");
    const section = tile("Not on the chart");
    expect(
      section.getByText(/Fair value gaps, order blocks and the indicator readings \(RSI, MACD, ATR, Bollinger Bands, Stochastic, ADX and VWAP\) are listed on the/),
    ).toBeTruthy();
    expect(section.getByRole("link", { name: "Analysis page" }).getAttribute("href")).toBe("#/analysis");
    const notes = section.getAllByRole("note").map((n) => n.textContent ?? "");
    expect(notes).toHaveLength(2);
    expect(notes[0]).toContain("Entry and exit markers");
    expect(notes[1]).toContain("Stop-loss and take-profit lines");
    for (const note of notes) expect(note).toContain("Needs the execution service (Stage 10).");
    // Stage 5 is built, so nothing on this page is promised for it any more
    expect(screen.queryByText(/Stage 5/)).toBeNull();
  });

  it("explains each kind of mark in words", () => {
    boot("/market");
    const section = tile("Analysis on the chart");
    expect(section.getByText("What the marks mean")).toBeTruthy();
    // some of these words are also the names of the checkboxes, so look at the definition terms themselves
    for (const term of ["Swing high or low", "BOS and CHoCH", "Sweep", "Equal highs and lows", "Dealing range", "Previous day and week"]) {
      expect(section.getAllByText(term).some((el) => el.tagName === "DT"), term).toBe(true);
    }
    expect(section.getByText(/It only becomes known a few candles later, so the newest ones appear after the fact\./)).toBeTruthy();
    expect(section.getByText(/The dashed line runs from that swing to the candle that broke it\./)).toBeTruthy();
  });
});

// The analysis is measured by the backend (recorded replies of the real backend code on SYNTHETIC candles, see
// analysisReplies.json). The chart stand-in reports what the page asked the chart to draw, so these tests pin down
// what is drawn, from which reply, and when. How it looks is checked in a real browser by scripts/smoke_dashboard.py.
describe("Live market: analysis on the chart", () => {
  type Drawn = { lines: string[]; markers: string[]; levels: string[]; offChart: number };
  const EMA ="Moving averages (EMA)";
  const SWINGS = "Swing highs and lows";
  const BREAKS = "Structure breaks (BOS, CHoCH)";
  const LIQUIDITY = "Liquidity sweeps and equal highs and lows";
  const RANGE = "Dealing range";
  const LEVELS = "Previous day and week high and low";
  const KINDS = [EMA, SWINGS, BREAKS, LIQUIDITY, RANGE, LEVELS];
  const OVERLAY = "GET /api/analysis/M1/overlay";

  const drawn = (): Drawn | null => {
    const raw = attr("data-overlay");
    return raw === null || raw === "none" ? null : (JSON.parse(raw) as Drawn);
  };
  const tick = (name: string) => fireEvent.click(screen.getByRole("checkbox", { name }));
  const overlayCalls = (calls: Call[]) => calls.filter((c) => c.path.includes("/overlay"));
  const legend = () =>
    within(screen.getByRole("list", { name: "Moving averages" }))
      .getAllByRole("listitem")
      .map((li) => [li.children[0]?.textContent, li.children[1]?.textContent]);
  const reply = (body: unknown, status = 200): Record<string, Route> => ({ [OVERLAY]: () => ({ status, body }) });
  const recordedFor = (timeframe: string) => ({ ...replies.overlay_M15, timeframe });

  /** Starts the page with stored candles at `times` (the recorded analysis covers RECORDED_TIMES) and waits for them. */
  const start = async (over: Record<string, Route> = {}, times: number[] = RECORDED_TIMES) => {
    const backend = boot(
      "/market",
      healthyRoutes({ "GET /api/market/candles": (call) => ({ body: candles(timeframeOf(call), times) }), ...over }),
    );
    await waitFor(() => expect(attr("data-bars")).toBe(String(times.length)));
    return backend;
  };
  const drawnAfterTicking = async (...names: string[]): Promise<Drawn> => {
    for (const name of names) tick(name);
    await waitFor(() => expect(drawn()).not.toBeNull());
    return drawn() as Drawn;
  };

  it("offers six things to draw, none chosen, and asks the backend for nothing until one is", async () => {
    const backend = await start();
    const group = screen.getByRole("group", { name: "What to draw on the chart" });
    const boxes = within(group).getAllByRole("checkbox") as HTMLInputElement[];
    expect(boxes.map((b) => b.closest("label")?.textContent)).toEqual(KINDS);
    expect(boxes.map((b) => b.checked)).toEqual([false, false, false, false, false, false]);
    expect(attr("data-overlay")).toBe("none");
    expect(screen.getByText("Nothing is drawn until you choose it. What is drawn is measured by the backend from its stored, closed candles.")).toBeTruthy();
    await new Promise((resolve) => setTimeout(resolve, 60));
    expect(backend.calls.filter((c) => c.path.startsWith("/api/analysis"))).toEqual([]);
  });

  it("draws the moving averages the backend measured, and lists where each one stands now", async () => {
    const backend = await start();
    // one line per average that has values; the 200 needs more candles than are stored, so it has none
    expect(await drawnAfterTicking(EMA)).toEqual({ lines: ["ema-9:142", "ema-20:131", "ema-50:101", "ema-100:51"], markers: [], levels: [], offChart: 0 });
    await waitFor(() =>
      expect(legend()).toEqual([
        ["EMA 9", "1993.64"],
        ["EMA 20", "1994.88"],
        ["EMA 50", "1995.26"],
        ["EMA 100", "1999.44"],
        ["EMA 200", "needs more candles"],
      ]),
    );
    expect(backend.calls.some((c) => c.path === "/api/analysis/M1/overlay?limit=600")).toBe(true);
    expect(screen.getByText(`Measured by the backend from 150 M1 candles, the newest opened ${fmtLocalDateTime(RECORDED_TIMES[149] as number)}.`)).toBeTruthy();
  });

  it("marks every swing high above its candle and every swing low below it", async () => {
    await start();
    // 23 swings, oldest first: l = low, h = high
    const order = [..."lhlhlhlhllhlhlhlhlhlhlh"];
    expect(await drawnAfterTicking(SWINGS)).toEqual({
      lines: [],
      markers: order.map((side) => (side === "h" ? "swing@aboveBar" : "swing@belowBar")),
      levels: [],
      offChart: 0,
    });
    expect(screen.queryByRole("list", { name: "Moving averages" })).toBeNull();
  });

  it("marks each break with its kind, and joins it to the swing it broke with a dashed line", async () => {
    await start();
    expect(await drawnAfterTicking(BREAKS)).toEqual({
      lines: [
        "break-up-1712842200:2",
        "break-up-1712862900:2",
        "break-down-1712873700:2",
        "break-up-1712895300:2",
        "break-down-1712904300:2",
        "break-down-1712933100:2",
        "break-up-1712939400:2",
      ],
      markers: ["BOS@aboveBar", "BOS@aboveBar", "CHoCH@belowBar", "CHoCH@aboveBar", "CHoCH@belowBar", "BOS@belowBar", "CHoCH@aboveBar"],
      levels: [],
      offChart: 0,
    });
  });

  it("marks sweeps, tells an equal sweep from an ordinary one, and draws the equal level as drawn by the backend", async () => {
    await start();
    expect(await drawnAfterTicking(LIQUIDITY)).toEqual({
      lines: [],
      markers: [
        "Sweep@aboveBar",
        "Sweep@belowBar",
        "Sweep@aboveBar",
        "Sweep@belowBar",
        "Sweep@belowBar",
        "Sweep@belowBar",
        "Sweep@belowBar",
        "Sweep@aboveBar",
        "Equal sweep@aboveBar",
        "Sweep@belowBar",
      ],
      levels: ["Equal highs=2012.118059801324"],
      offChart: 0,
    });
  });

  it("draws the dealing range at the prices the backend measured", async () => {
    await start();
    expect(await drawnAfterTicking(RANGE)).toEqual({
      lines: [],
      markers: [],
      levels: ["Range high=2012.118059801324", "Equilibrium=1997.4498562132144", "Range low=1982.781652625105"],
      offChart: 0,
    });
  });

  it("draws the previous day's and week's high and low", async () => {
    await start();
    expect(await drawnAfterTicking(LEVELS)).toEqual({
      lines: [],
      markers: [],
      levels: ["Previous day high=1642.0156374700377", "Previous day low=1529.8455362024624", "Previous week high=1722.2351547845453", "Previous week low=1490.8338907169368"],
      offChart: 0,
    });
  });

  describe("when the previous day levels are old", () => {
    const withDaysBack = (days_back: number) => ({
      ...recordedFor("M1"),
      overlay: { ...replies.overlay_M15.overlay, levels: { ...replies.overlay_M15.overlay.levels, days_back } },
    });
    const STALE = "The previous day levels come from a daily candle 612 days before the newest analysed candle (normally 1 to 4), so they are out of date.";

    it("labels the two day lines with their age, leaves the week lines alone, and says so in words", async () => {
      await start(reply(withDaysBack(612)));
      expect((await drawnAfterTicking(LEVELS)).levels).toEqual([
        "Previous day high (612 days old)=1642.0156374700377",
        "Previous day low (612 days old)=1529.8455362024624",
        "Previous week high=1722.2351547845453",
        "Previous week low=1490.8338907169368",
      ]);
      expect(screen.getByText(STALE)).toBeTruthy();
    });

    it("says nothing about age at a normal distance, even a long weekend (4 days)", async () => {
      await start(reply(withDaysBack(4)));
      expect((await drawnAfterTicking(LEVELS)).levels[0]).toBe("Previous day high=1642.0156374700377");
      expect(screen.queryByText(/out of date/)).toBeNull();
    });

    it("warns from the fifth day on", async () => {
      await start(reply(withDaysBack(5)));
      expect((await drawnAfterTicking(LEVELS)).levels[0]).toBe("Previous day high (5 days old)=1642.0156374700377");
      expect(screen.getByText(/5 days before the newest analysed candle/)).toBeTruthy();
    });

    it("does not mention the levels' age when the levels are not being drawn", async () => {
      await start(reply(withDaysBack(612)));
      await drawnAfterTicking(EMA);
      expect(screen.queryByText(/out of date/)).toBeNull();
      tick(LEVELS);
      expect(await screen.findByText(STALE)).toBeTruthy();
      tick(LEVELS);
      await waitFor(() => expect(screen.queryByText(/out of date/)).toBeNull());
    });

    it("has no age to report when the backend found no daily candle", async () => {
      const none = { ...replies.overlay_M15.overlay, levels: null };
      await start(reply({ ...recordedFor("M1"), overlay: none }));
      await drawnAfterTicking(EMA);
      tick(LEVELS);
      await waitFor(() => expect(drawn()?.levels).toEqual([]));
      expect(screen.queryByText(/out of date/)).toBeNull();
    });
  });

  it("draws all six together from one request", async () => {
    const backend = await start();
    const all = await drawnAfterTicking(...KINDS);
    // 4 averages and 7 break lines; 23 swings, 7 breaks and 10 sweeps; 1 equal level, 3 range lines, 4 prior levels
    expect([all.lines.length, all.markers.length, all.levels.length, all.offChart]).toEqual([11, 40, 8, 0]);
    expect(overlayCalls(backend.calls)).toHaveLength(1);
  });

  it("draws a second kind from the reply it already has, instead of asking again", async () => {
    const backend = await start();
    await drawnAfterTicking(SWINGS);
    tick(RANGE);
    await waitFor(() => expect(drawn()?.levels).toHaveLength(3));
    expect(drawn()?.markers).toHaveLength(23);
    expect(overlayCalls(backend.calls)).toHaveLength(1);
    tick(SWINGS);
    await waitFor(() => expect(drawn()?.markers).toEqual([]));
    expect(drawn()?.levels).toHaveLength(3);
  });

  it("stops drawing and asking when everything is unticked, and asks afresh when something is ticked again", async () => {
    const backend = await start();
    await drawnAfterTicking(SWINGS);
    expect(overlayCalls(backend.calls)).toHaveLength(1);
    tick(SWINGS);
    await waitFor(() => expect(attr("data-overlay")).toBe("none"));
    expect(screen.getByText(/^Nothing is drawn until you choose it\./)).toBeTruthy();
    await new Promise((resolve) => setTimeout(resolve, 60));
    expect(overlayCalls(backend.calls)).toHaveLength(1);
    tick(RANGE);
    await waitFor(() => expect(drawn()?.levels).toHaveLength(3));
    expect(overlayCalls(backend.calls)).toHaveLength(2);
    expect(drawn()?.markers).toEqual([]);
  });

  it("counts the marks whose candles are not on the chart, and draws none of them", async () => {
    // the chart holds the newest 40 of the 150 candles the analysis covers: 5 of the 23 swings are among them
    await start({}, RECORDED_TIMES.slice(-40));
    const result = await drawnAfterTicking(SWINGS);
    expect(result.markers).toHaveLength(5);
    expect(result.offChart).toBe(18);
    expect(screen.getByText("18 marks are not drawn because their candles are not on the chart.")).toBeTruthy();
    expect(screen.getByText(`Measured by the backend from 150 M1 candles, the newest opened ${fmtLocalDateTime(RECORDED_TIMES[149] as number)}.`)).toBeTruthy();
  });

  it("says so in the singular when one mark is not on the chart", async () => {
    // dropping the oldest four candles takes out the oldest swing, and only that
    await start({}, RECORDED_TIMES.slice(4));
    const result = await drawnAfterTicking(SWINGS);
    expect(result.markers).toHaveLength(22);
    expect(result.offChart).toBe(1);
    expect(screen.getByText("1 mark is not drawn because its candle is not on the chart.")).toBeTruthy();
  });

  it("says nothing about marks that are off the chart when none are", async () => {
    await start();
    await drawnAfterTicking(SWINGS);
    expect(screen.queryByText(/not drawn because/)).toBeNull();
  });

  it("draws an average only over the candles that are on the chart", async () => {
    await start({}, RECORDED_TIMES.slice(-40));
    const result = await drawnAfterTicking(EMA);
    expect(result.lines).toEqual(["ema-9:40", "ema-20:40", "ema-50:40", "ema-100:40"]);
  });

  it("says when the chart has newer candles than the analysis covers, and that it catches up", async () => {
    const newest = RECORDED_TIMES[149] as number;
    await start({}, [...RECORDED_TIMES, newest + 900, newest + 1800]);
    tick(EMA);
    expect(
      await screen.findByText(
        `Measured by the backend from 150 M1 candles, the newest opened ${fmtLocalDateTime(newest)}. It is 2 candles behind the chart and catches up at the next refresh.`,
      ),
    ).toBeTruthy();
  });

  it("says it in the singular when the chart is one candle ahead", async () => {
    const newest = RECORDED_TIMES[149] as number;
    await start({}, [...RECORDED_TIMES, newest + 900]);
    tick(EMA);
    expect(
      await screen.findByText(
        `Measured by the backend from 150 M1 candles, the newest opened ${fmtLocalDateTime(newest)}. It is 1 candle behind the chart and catches up at the next refresh.`,
      ),
    ).toBeTruthy();
  });

  it("says nothing about being behind when the analysis is as new as the chart", async () => {
    await start();
    await drawnAfterTicking(EMA);
    expect(screen.queryByText(/behind the chart/)).toBeNull();
  });

  it("draws what a short history allows and says which averages need more candles", async () => {
    const times = replies.overlay_warmup.overlay.times;
    await start(reply({ ...replies.overlay_warmup, timeframe: "M1" }), times);
    // 12 candles: only EMA 9 has values (the last 4 candles), and there are no daily candles to take levels from
    expect(await drawnAfterTicking(EMA, LEVELS)).toEqual({ lines: ["ema-9:4"], markers: [], levels: [], offChart: 0 });
    await waitFor(() =>
      expect(legend()).toEqual([
        ["EMA 9", "1996.99"],
        ["EMA 20", "needs more candles"],
        ["EMA 50", "needs more candles"],
        ["EMA 100", "needs more candles"],
        ["EMA 200", "needs more candles"],
      ]),
    );
    expect(screen.getByText(`Measured by the backend from 12 M1 candles, the newest opened ${fmtLocalDateTime(times[11] as number)}.`)).toBeTruthy();
    expect(screen.getByText("D1: no candles stored, so there are no previous day or week levels")).toBeTruthy();
  });

  it("says there is no dealing range yet, instead of drawing one, only when the range was asked for", async () => {
    const noRange = { ...recordedFor("M1"), overlay: { ...replies.overlay_M15.overlay, dealing_range: null } };
    await start(reply(noRange));
    expect(await drawnAfterTicking(SWINGS)).toHaveProperty("markers.length", 23);
    expect(screen.queryByText(/No dealing range yet/)).toBeNull();
    tick(RANGE);
    expect(await screen.findByText("No dealing range yet. It needs a confirmed swing high above a confirmed swing low.")).toBeTruthy();
    expect(drawn()?.levels).toEqual([]);
  });

  it("shows the backend's warnings, such as candles that rest on an assumed clock offset", async () => {
    const warning = "M1: 150 of 150 candles use an assumed server-time offset, so their times may be shifted";
    await start(reply({ ...recordedFor("M1"), assumed_offset_bars: 150, warnings: [warning] }));
    await drawnAfterTicking(EMA);
    expect(screen.getByText(warning)).toBeTruthy();
  });

  it("says there is nothing to draw when the backend has no candles to analyse", async () => {
    await start(reply({ ...replies.overlay_empty, timeframe: "M1" }));
    tick(EMA);
    expect((await tile("Analysis on the chart").findByRole("status")).textContent).toBe("Nothing to draw. no candles stored for this timeframe");
    expect(attr("data-overlay")).toBe("none");
    expect(screen.queryByRole("list", { name: "Moving averages" })).toBeNull();
  });

  it("shows the backend's own words when it refuses, and draws nothing, while the candles stay", async () => {
    await start(reply({ state: "invalid_candles", detail: "M1: candles are out of order" }, 503));
    tick(SWINGS);
    expect((await tile("Analysis on the chart").findByRole("alert")).textContent).toBe("M1: candles are out of order");
    expect(attr("data-overlay")).toBe("none");
    expect(attr("data-bars")).toBe("150");
  });

  it("treats a reply of the wrong shape as an error, and draws none of it", async () => {
    const bad = JSON.parse(JSON.stringify(recordedFor("M1")));
    bad.overlay.swings[0].price = "1990.98";
    await start(reply(bad));
    tick(SWINGS);
    const alert = await tile("Analysis on the chart").findByRole("alert");
    expect(alert.textContent).toMatch(/^Unexpected reply from \/api\/analysis\/M1\/overlay\?limit=600: .*swings.*price/);
    expect(attr("data-overlay")).toBe("none");
  });

  it("asks for the timeframe that was picked, and never draws the old timeframe's marks under the new name", async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    const backend = await start({
      "GET /api/analysis/H1/overlay": async () => {
        await held;
        return { body: recordedFor("H1") };
      },
    });
    expect((await drawnAfterTicking(BREAKS)).markers).toHaveLength(7);
    fireEvent.click(screen.getByRole("button", { name: "H1" }));
    await waitFor(() => expect(attr("data-reset-key")).toBe("H1"));
    expect(await tile("Analysis on the chart").findByText("Loading the analysis.")).toBeTruthy();
    expect(attr("data-overlay")).toBe("none");
    expect(backend.calls.some((c) => c.path === "/api/analysis/H1/overlay?limit=600")).toBe(true);
    // the H1 candles are already on the chart while its analysis is on its way
    await waitFor(() => expect(attr("data-bars")).toBe("150"));
    await act(async () => release());
    await waitFor(() => expect(drawn()?.markers).toHaveLength(7));
    expect(screen.getByText(/^Measured by the backend from 150 H1 candles/)).toBeTruthy();
  });

  it("only reads: no request but GET, no admin token, and nothing kept in the browser", async () => {
    const backend = await start();
    await drawnAfterTicking(...KINDS);
    expect(overlayCalls(backend.calls).length).toBeGreaterThan(0);
    expect(backend.calls.filter((c) => c.method !== "GET")).toEqual([]);
    for (const call of backend.calls) expect(Object.keys(call.headers).map((h) => h.toLowerCase())).not.toContain("x-admin-token");
    expect(localStorage.length + sessionStorage.length).toBe(0);
  });

  it("leaves the candles, the bid and the price format exactly as they were", async () => {
    await start();
    await waitFor(() => expect(attr("data-digits")).toBe("2"));
    await waitFor(() => expect(attr("data-bid")).toBe("3762.9:live"));
    const shown = () => [attr("data-bars"), attr("data-hollow"), attr("data-digits"), attr("data-bid"), attr("data-reset-key"), chart().getAttribute("aria-label")];
    const before = shown();
    await drawnAfterTicking(...KINDS);
    expect(shown()).toEqual(before);
  });
});
