// The Analysis page against the pretend backend, serving replies the real backend code recorded on SYNTHETIC
// candles (tests/analysisReplies.json). The numbers asserted below are read off those replies and written out
// as the text a person should see, so a page that shows a wrong, rounded-away or invented number fails.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { fmtLocalDateTime } from "../src/lib/format";
import { boot } from "./app";
import { healthyRoutes, type Route } from "./helpers";
import replies from "./analysisReplies.json";

const asText = (el: Element | null | undefined) => el?.textContent ?? "";

/** The label and value of every row in the tile with this heading. */
const rowsOf = (title: string): Record<string, string> => {
  const section = screen.getByRole("heading", { name: title }).closest("section");
  if (!section) throw new Error(`there is no tile called ${title}`);
  return Object.fromEntries([...section.querySelectorAll("dt")].map((dt) => [asText(dt), asText(dt.nextElementSibling)]));
};

/** The items of the list under the sub-heading with this name. */
const itemsUnder = (heading: string): string[] => {
  const block = screen.getByRole("heading", { name: heading }).parentElement;
  return [...(block?.querySelectorAll("li") ?? [])].map(asText);
};

const reply = (body: unknown, status = 200): Route => () => ({ status, body });
const tableRow = (name: string) => {
  const table = screen.getByRole("table", { name: "Bias of each timeframe" });
  const row = within(table)
    .getAllByRole("row")
    .find((r) => within(r).queryByRole("rowheader")?.textContent?.startsWith(name));
  if (!row) throw new Error(`the table has no row for ${name}`);
  return row;
};
const cells = (row: HTMLElement) => within(row).getAllByRole("cell").map(asText);

describe("Analysis: all timeframes", () => {
  it("shows the overall view the backend reported, and when it was measured", async () => {
    boot("/analysis");
    await waitFor(() => expect(rowsOf("All timeframes")).toMatchObject({ Score: "-0.03", Agreement: "Not applicable", "Based on": "D1, H4, H1, M15, M5" }));
    expect(rowsOf("All timeframes")["Overall bias"]).toContain("neutral");
    expect(screen.getByText("Potential bullish setup while the overall bias is neutral, not yet confirmed on M5.")).toBeTruthy();
    expect(screen.getByText(`As of ${fmtLocalDateTime(1712966400)}`)).toBeTruthy();
  });

  it("has one row per timeframe with its role, weight, bias, score and every vote", async () => {
    boot("/analysis");
    await screen.findByRole("table", { name: "Bias of each timeframe" });
    expect(within(tableRow("D1")).getByRole("rowheader").textContent).toBe("D1overall direction, weight 0.30");
    expect(cells(tableRow("D1"))).toEqual(["●neutralscore 0.00", "neutral", "neutral", "neutral", "ADX 18.6, not trending", "normal", "premiumclose 1607.85"]);
    expect(cells(tableRow("H4"))).toEqual(["▼bearishscore -0.67", "down", "down", "neutral", "ADX 17.0, not trending", "normal", "discountclose 1817.94"]);
    expect(cells(tableRow("H1"))).toEqual(["●neutralscore +0.33", "up", "neutral", "neutral", "ADX 27.4, trending", "normal", "premiumclose 2025.65"]);
    expect(cells(tableRow("M15"))).toEqual(["●neutralscore 0.00", "down", "neutral", "up", "ADX 17.3, not trending", "normal", "discountclose 1994.40"]);
    expect(cells(tableRow("M5"))).toEqual(["▲bullishscore +0.67", "neutral", "up", "up", "ADX 24.0, not trending", "normal", "premiumclose 1996.83"]);
    expect(within(tableRow("M5")).getByRole("rowheader").textContent).toBe("M5entry confirmation, weight 0.10");
  });

  it("names the indicators behind a vote when it is hovered", async () => {
    boot("/analysis");
    await screen.findByRole("table", { name: "Bias of each timeframe" });
    const h1 = within(tableRow("H1")).getAllByRole("cell");
    expect([h1[1]?.getAttribute("title"), h1[2]?.getAttribute("title"), h1[3]?.getAttribute("title")]).toEqual([
      "ema stack up, macd up",
      "rsi up, stochastic down",
      "swing pattern neutral, last break up",
    ]);
  });

  it("lists the timeframes in conflict, the setup and the previous day and week", async () => {
    boot("/analysis");
    await screen.findByText("H4 is bearish while M5 is bullish.");
    expect(rowsOf("All timeframes")).toMatchObject({
      Direction: "bullish",
      "Sweep on M15": "swing low swept at 1982.78, 2 candles ago",
      "Confirmation on M5": "Not yet",
    });
    await waitFor(() =>
      expect(rowsOf("All timeframes")).toMatchObject({
        "Previous day high": "1642.02",
        "Previous day low": "1529.85",
        "Previous week high": "1722.24",
        "Previous week low": "1490.83",
        "Week built from": "7 daily candles",
      }),
    );
    expect(screen.getByText(/It needs at least 2 votes, and is bullish at \+0\.40 or more and bearish at -0\.40 or less\./)).toBeTruthy();
  });

  it("says plainly when a timeframe has too little data, with the backend's reason, and shows no score for it", async () => {
    boot("/analysis", healthyRoutes({ "GET /api/analysis/mtf": reply(replies.mtf_partial) }));
    await screen.findByRole("table", { name: "Bias of each timeframe" });
    expect(cells(tableRow("M15"))).toEqual(["Not enough data. fewer than 2 families could vote (12 bars) (12 candles stored.)"]);
    expect(cells(tableRow("D1"))).toEqual(["Not enough data. no candles stored for this timeframe (0 candles stored.)"]);
    expect(rowsOf("All timeframes")).toMatchObject({ Score: "None", Agreement: "Not applicable", "Based on": "No timeframe" });
    expect(rowsOf("All timeframes")["Overall bias"]).toContain("not enough data");
    expect(screen.getByText("Not enough stored candles to judge a bias.")).toBeTruthy();
    expect(screen.getByText("None. Fewer than two timeframes have a direction.")).toBeTruthy();
    expect(screen.getByText("No liquidity sweep on M15 in the last 12 candles.")).toBeTruthy();
    expect(screen.getByText("There are no daily candles to take them from.")).toBeTruthy();
    for (const warning of replies.mtf_partial.warnings) expect(screen.getByText(warning)).toBeTruthy();
  });

  it("with no candles stored at all, says so for the setup and gives no levels", async () => {
    boot("/analysis", healthyRoutes({ "GET /api/analysis/mtf": reply(replies.mtf_empty) }));
    await screen.findByText("No M15 candles are stored, so there is no setup to look for.");
    expect(screen.getByText("There are no daily candles to take them from.")).toBeTruthy();
    const tile = screen.getByRole("heading", { name: "All timeframes" }).closest("section");
    expect(tile).not.toBeNull();
    // nothing was measured, so the tile must not claim a time it was measured at
    expect(within(tile as HTMLElement).queryByText(/^As of /)).toBeNull();
    expect(rowsOf("All timeframes")).toMatchObject({ Score: "None", "Based on": "No timeframe" });
  });

  it("shows the backend's own words when it refuses, and nothing else from that part", async () => {
    boot(
      "/analysis",
      healthyRoutes({ "GET /api/analysis/mtf": reply({ state: "invalid_candles", detail: "M15: the candle at 14 Apr 10:00 has a high below its low" }, 503) }),
    );
    expect((await screen.findByRole("alert")).textContent).toBe("M15: the candle at 14 Apr 10:00 has a high below its low");
    expect(screen.queryByRole("table", { name: "Bias of each timeframe" })).toBeNull();
    // the part for one timeframe is a separate request, and still works
    await waitFor(() => expect(rowsOf("Indicators")).toHaveProperty("RSI"));
  });

  it("treats a reply that does not match the contract as an error, not as numbers", async () => {
    const bad = JSON.parse(JSON.stringify(replies.mtf));
    bad.timeframes.H1.score = null; // a bias with no score
    boot("/analysis", healthyRoutes({ "GET /api/analysis/mtf": reply(bad) }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/^Unexpected reply from \/api\/analysis\/mtf\?limit=600: .*timeframes\.H1: status "ok" does not match the score/);
    expect(screen.queryByRole("table", { name: "Bias of each timeframe" })).toBeNull();
  });
});

describe("Analysis: one timeframe", () => {
  it("shows every indicator as the backend measured it, and the EMA that needs more candles as exactly that", async () => {
    const backend = boot("/analysis");
    await waitFor(() => expect(rowsOf("Indicators")["EMA 9"]).toBe("1993.64"));
    expect(rowsOf("Indicators")).toEqual({
      "EMA 9": "1993.64",
      "EMA 20": "1994.88",
      "EMA 50": "1995.26",
      "EMA 100": "1999.44",
      "EMA 200": "Not enough candles yet",
      RSI: "49.7",
      "MACD line": "-0.56",
      "MACD signal": "0.61",
      "MACD histogram": "-1.17",
      "ATR (Wilder)": "8.47",
      "ATR (simple average)": "8.86",
      "Bollinger upper": "2009.39",
      "Bollinger middle": "1996.04",
      "Bollinger lower": "1982.70",
      "Bollinger %B": "0.44",
      "Bollinger bandwidth": "1.34%",
      "Stochastic %K": "33.1",
      "Stochastic %D": "23.4",
      ADX: "17.3",
      "+DI": "16.8",
      "-DI": "19.1",
      VWAP: "2000.05",
    });
    expect(screen.getByText(/VWAP uses tick volume, restarts at 00:00 UTC\./)).toBeTruthy();
    expect(backend.calls.some((c) => c.path === "/api/analysis/M15?limit=600")).toBe(true);
  });

  it("says when VWAP is not reported for a timeframe, instead of showing a number", async () => {
    // the backend reports VWAP only for one-hour candles and shorter, so an H4 reply says "not applicable"
    const h4 = JSON.parse(JSON.stringify({ ...replies.analysis_M15, timeframe: "H4" }));
    h4.analysis.indicators.vwap = { value: null, applicable: false, basis: null };
    boot("/analysis", healthyRoutes({ "GET /api/analysis/H4": reply(h4) }));
    await waitFor(() => expect(rowsOf("Indicators").VWAP).toBe("2000.05")); // M15 has a VWAP
    fireEvent.click(screen.getByRole("button", { name: "H4" }));
    await waitFor(() => expect(rowsOf("Indicators").VWAP).toBe("Not reported on this timeframe"));
    expect(screen.getByText(/VWAP is only reported for one-hour candles and shorter\./)).toBeTruthy();
  });

  it("shows the structure: state, swings, last break, dealing range and where the close sits in it", async () => {
    boot("/analysis");
    await waitFor(() => expect(rowsOf("Market structure")["Dealing range"]).toBe("1982.78 to 2012.12"));
    expect(rowsOf("Market structure")).toEqual({
      State: "bullish",
      "Swing pattern": "HH+HL",
      "Trend (from the last break)": "bullish",
      "Last swing high": `2012.12, candle opened ${fmtLocalDateTime(1712957400)}`,
      "Last swing low": `1982.78, candle opened ${fmtLocalDateTime(1712951100)}`,
      "Last break": "CHoCH up at 1992.50, 29 candles ago",
      "Dealing range": "1982.78 to 2012.12",
      Equilibrium: "1997.45",
      "Close is in the": "discount zone, 40% of the way up the range",
    });
  });

  it("lists the recent breaks, open gaps and blocks, sweeps and equal levels with their numbers", async () => {
    boot("/analysis");
    await waitFor(() => expect(itemsUnder("Recent breaks")).toHaveLength(2));
    expect(itemsUnder("Recent breaks")).toEqual([
      `BOS down at 1978.86, ${fmtLocalDateTime(1712933100)}, 36 candles ago`,
      `CHoCH up at 1992.50, ${fmtLocalDateTime(1712939400)}, 29 candles ago`,
    ]);
    expect(itemsUnder("Open fair value gaps")).toEqual([
      `bearish gap from 2013.90 to 2015.22 (size 1.32), formed ${fmtLocalDateTime(1712903400)}, price has traded into it`,
      `bullish gap from 1979.08 to 1982.13 (size 3.05), formed ${fmtLocalDateTime(1712938500)}, price has traded into it`,
      `bearish gap from 1999.24 to 2001.38 (size 2.15), formed ${fmtLocalDateTime(1712960100)}, price has traded into it`,
      `bullish gap from 1990.05 to 1992.38 (size 2.32), formed ${fmtLocalDateTime(1712965500)}, untouched`,
    ]);
    expect(itemsUnder("Open order blocks")).toEqual([
      `bullish block from 1973.98 to 1982.17, candle opened ${fmtLocalDateTime(1712934900)}, after a CHoCH, price has traded into it`,
    ]);
    expect(itemsUnder("Recent liquidity sweeps")).toEqual([
      "Swing low swept at 1974.88, wick 1.20 beyond, 36 candles ago",
      "Swing high swept at 1997.49, wick 0.12 beyond, 27 candles ago",
      "Swing high swept at 2011.65, wick 0.47 beyond, 2 swings taken, an equal level, 9 candles ago",
      "Swing low swept at 1982.78, wick 0.78 beyond, 2 candles ago",
    ]);
    expect(itemsUnder("Open equal highs and lows")).toEqual(["Equal highs at 2012.12"]);
  });

  it("shows the volatility, the latest breakout and that there is no failed one", async () => {
    boot("/analysis");
    await waitFor(() => expect(rowsOf("Volatility and breakouts")["Latest breakout"]).toBe("up through 1998.08, 23 candles ago"));
    expect(rowsOf("Volatility and breakouts")).toEqual({
      Volatility: "normal",
      "ATR compared with its recent average": "1.05",
      "Latest breakout": "up through 1998.08, 23 candles ago",
      "Latest failed breakout": "None in the recent window",
    });
  });

  it("shows the settings the backend used, and says the page cannot change them", async () => {
    boot("/analysis");
    await waitFor(() => expect(rowsOf("Settings used")["EMA periods"]).toBe("9, 20, 50, 100, 200"));
    expect(rowsOf("Settings used")).toMatchObject({
      "MACD (fast, slow, signal)": "12, 26, 9",
      "Stochastic (K, smoothing, D)": "14, 3, 3",
      "Swing strength (candles on each side)": "3",
      "Bollinger width (standard deviations)": "2",
      "Equal level tolerance (in ATRs)": "0.1",
      "Volatility averaging window (candles)": "50",
      "Most items listed": "5",
    });
    expect(screen.getByText("These are the backend's settings. This page cannot change them.")).toBeTruthy();
  });

  it("leaves every reading that cannot be computed yet empty, in words, never as zero", async () => {
    const warm = { ...replies.analysis_warmup };
    boot("/analysis", healthyRoutes({ "GET /api/analysis/M15": reply(warm) }));
    await waitFor(() => expect(rowsOf("Indicators")["EMA 9"]).toBe("1996.99"));
    const indicators = rowsOf("Indicators");
    for (const label of ["EMA 20", "EMA 50", "EMA 100", "EMA 200", "RSI", "MACD line", "MACD signal", "MACD histogram", "ATR (Wilder)", "Bollinger upper", "Stochastic %K", "ADX", "+DI", "-DI"]) {
      expect(indicators[label], label).toBe("Not enough candles yet");
    }
    expect(indicators.VWAP).toBe("1998.29");
    expect(rowsOf("Market structure")).toMatchObject({
      State: "Needs two swing highs and two swing lows",
      "Swing pattern": "None yet",
      "Trend (from the last break)": "No break yet",
      "Last break": "None yet",
      "Dealing range": "1990.23 to 2008.81",
    });
    expect(rowsOf("Volatility and breakouts")).toMatchObject({ Volatility: "Not enough candles yet", "Latest breakout": "None in the recent window" });
    expect(itemsUnder("Recent breaks")).toEqual([]);
  });

  it("with no candles stored, says there is nothing to analyse and shows no indicator tiles", async () => {
    boot("/analysis", healthyRoutes({ "GET /api/analysis/M15": reply(replies.analysis_empty) }));
    expect((await screen.findByRole("status")).textContent).toBe("Nothing to analyse. no candles stored for this timeframe");
    expect(screen.queryByRole("heading", { name: "Indicators" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Market structure" })).toBeNull();
  });

  it("shows the backend's words when it refuses, and nothing from the timeframe's tiles", async () => {
    boot("/analysis", healthyRoutes({ "GET /api/analysis/M15": reply({ state: "invalid_candles", detail: "M15: candles are out of order" }, 503) }));
    await waitFor(() => expect(screen.getAllByRole("alert").map(asText)).toContain("M15: candles are out of order"));
    expect(screen.queryByRole("heading", { name: "Indicators" })).toBeNull();
  });

  it("treats a reply of the wrong shape as an error, not as numbers", async () => {
    const bad = JSON.parse(JSON.stringify(replies.analysis_M15));
    bad.analysis.indicators.rsi = "49.7";
    boot("/analysis", healthyRoutes({ "GET /api/analysis/M15": reply(bad) }));
    await waitFor(() => expect(screen.getAllByRole("alert").map(asText).join("\n")).toMatch(/Unexpected reply from \/api\/analysis\/M15\?limit=600: .*indicators\.rsi: expected a number/));
    expect(screen.queryByRole("heading", { name: "Indicators" })).toBeNull();
  });

  it("asks for the timeframe that was picked, and never shows the old one's numbers under the new name", async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => (release = resolve));
    const backend = boot(
      "/analysis",
      healthyRoutes({
        "GET /api/analysis/H1": async () => {
          await held;
          return { body: { ...replies.analysis_warmup, timeframe: "H1" } };
        },
      }),
    );
    await waitFor(() => expect(rowsOf("Indicators")["EMA 9"]).toBe("1993.64"));
    expect(screen.getByRole("button", { name: "M15" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "H1" }));
    expect(await screen.findByText("Loading the H1 analysis.")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Indicators" })).toBeNull();
    expect(screen.getByRole("button", { name: "H1" }).getAttribute("aria-pressed")).toBe("true");
    expect(backend.calls.some((c) => c.path === "/api/analysis/H1?limit=600")).toBe(true);
    await act(async () => release());
    await waitFor(() => expect(rowsOf("Indicators")["EMA 9"]).toBe("1996.99"));
    expect(screen.getByRole("heading", { name: "Indicators" }).parentElement?.textContent).toContain("H1");
  });
});

describe("Analysis: how old the previous day levels are", () => {
  const withLevels = (over: Record<string, unknown>) => reply({ ...replies.mtf, levels: { ...replies.mtf.levels, ...over } });
  const NOTE = /out of date\./;

  it("names the daily candle the levels come from and how far back it is", async () => {
    boot("/analysis");
    await waitFor(() =>
      expect(rowsOf("All timeframes")["Previous day candle"]).toBe(`opened ${fmtLocalDateTime(1712880000)}, 1 day before the analysed candle`),
    );
    expect(screen.queryByText(NOTE)).toBeNull();
  });

  it("does not warn over a weekend or a long weekend (3 and 4 days)", async () => {
    boot("/analysis", healthyRoutes({ "GET /api/analysis/mtf": withLevels({ days_back: 3 }) }));
    await waitFor(() => expect(rowsOf("All timeframes")["Previous day candle"]).toContain(", 3 days before the analysed candle"));
    expect(screen.queryByText(NOTE)).toBeNull();
  });

  it("warns, in words, when the newest daily candle is far older than the analysed candle, and still shows the prices", async () => {
    boot("/analysis", healthyRoutes({ "GET /api/analysis/mtf": withLevels({ days_back: 612 }) }));
    expect(
      await screen.findByText("The newest complete daily candle is 612 days before the analysed candle (normally 1 to 4), so the previous day levels are out of date."),
    ).toBeTruthy();
    expect(rowsOf("All timeframes")).toMatchObject({
      "Previous day high": "1642.02",
      "Previous day low": "1529.85",
      "Previous day candle": `opened ${fmtLocalDateTime(1712880000)}, 612 days before the analysed candle`,
    });
  });

  it("starts warning at the fifth day, not before", async () => {
    boot("/analysis", healthyRoutes({ "GET /api/analysis/mtf": withLevels({ days_back: 5 }) }));
    expect(await screen.findByText(/5 days before the analysed candle \(normally 1 to 4\)/)).toBeTruthy();
  });

  it("says None, and does not warn, when the backend gave no daily candle to date them by", async () => {
    boot(
      "/analysis",
      healthyRoutes({ "GET /api/analysis/mtf": withLevels({ day_candle_open: null, days_back: null, previous_day_high: null, previous_day_low: null }) }),
    );
    await waitFor(() => expect(rowsOf("All timeframes")["Previous day candle"]).toBe("None"));
    expect(rowsOf("All timeframes")).toMatchObject({ "Previous day high": "None", "Previous day low": "None" });
    expect(screen.queryByText(NOTE)).toBeNull();
  });
});

describe("Analysis: what the page does and does not do", () => {
  it("only reads: no request but GET, no admin token, and nothing kept in the browser", async () => {
    const backend = boot("/analysis");
    await waitFor(() => expect(rowsOf("Indicators")["EMA 9"]).toBe("1993.64"));
    await screen.findByRole("table", { name: "Bias of each timeframe" });
    const asked = backend.calls.filter((c) => c.path.startsWith("/api/analysis"));
    expect(asked.length).toBeGreaterThanOrEqual(2);
    expect(backend.calls.filter((c) => c.method !== "GET")).toEqual([]);
    for (const call of asked) expect(Object.keys(call.headers).map((h) => h.toLowerCase())).not.toContain("x-admin-token");
    expect(localStorage.length + sessionStorage.length).toBe(0);
    expect(screen.getByText(/It is not a signal, and nothing on this page places an order\./)).toBeTruthy();
  });
});
