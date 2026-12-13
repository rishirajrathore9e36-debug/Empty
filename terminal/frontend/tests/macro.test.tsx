// The Macro page against the pretend backend, serving replies the real backend code recorded on SYNTHETIC data
// (tests/macroReplies.json, written by scripts/record_macro_fixtures.py). The numbers asserted below are read off
// those replies and written out as the text a person should see, so a page that shows a wrong, rounded-away,
// invented or missing number fails.
import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { fmtIsoLocal, fmtIsoUtc } from "../src/lib/format";
import { boot } from "./app";
import { healthyRoutes, type Route } from "./helpers";
import macro from "./macroReplies.json";

const asText = (el: Element | null | undefined) => el?.textContent ?? "";
const reply = (body: unknown, status = 200): Route => () => ({ status, body });

const tile = (title: string) => {
  const section = screen.getByRole("heading", { name: title }).closest("section");
  if (!section) throw new Error(`there is no tile called ${title}`);
  return within(section as HTMLElement);
};
const rowsOf = (title: string): Record<string, string> => {
  const section = screen.getByRole("heading", { name: title }).closest("section");
  return Object.fromEntries([...(section?.querySelectorAll("dt") ?? [])].map((dt) => [asText(dt), asText(dt.nextElementSibling)]));
};
const tableRow = (table: string, name: string) => {
  const row = within(screen.getByRole("table", { name }))
    .getAllByRole("row")
    .find((r) => within(r).queryByRole("rowheader")?.textContent?.startsWith(table));
  if (!row) throw new Error(`the table ${name} has no row for ${table}`);
  return row;
};
const cells = (row: HTMLElement) => within(row).getAllByRole("cell").map(asText);

const routesFor = (prefix: "working_" | "partial_" | "none_", over: Record<string, Route> = {}) =>
  healthyRoutes({
    "GET /api/macro/series": reply((macro as Record<string, unknown>)[`${prefix}series`]),
    "GET /api/macro/calendar": reply((macro as Record<string, unknown>)[`${prefix}calendar`]),
    "GET /api/macro/bias": reply((macro as Record<string, unknown>)[`${prefix}bias`]),
    "GET /api/macro/restriction": reply((macro as Record<string, unknown>)[`${prefix}restriction`]),
    ...over,
  });

describe("Macro: it is a live page, not a placeholder", () => {
  it("has its own heading and no 'not available' placeholder", async () => {
    boot("/macro");
    await screen.findByRole("heading", { name: "Macro bias" });
    expect(screen.getByRole("heading", { level: 1, name: "Macro" })).toBeTruthy();
    expect(screen.queryByText("Not available")).toBeNull();
    expect(screen.getByText(/nothing is estimated, and nothing here is written by an AI/)).toBeTruthy();
  });
});

describe("Macro: the bias", () => {
  it("shows the bias, the score and how many families voted, as the backend reported them", async () => {
    boot("/macro");
    await waitFor(() => expect(rowsOf("Macro bias")).toMatchObject({ Score: "+0.20", "Families that voted": "4 of 4" }));
    expect(rowsOf("Macro bias")["Bias for gold"]).toContain("neutral");
    expect(screen.getByText(/These are written rules of thumb about how gold has tended to react/)).toBeTruthy();
  });

  it("has one row per family with its vote, weight and reason", async () => {
    boot("/macro");
    await screen.findByRole("table", { name: "Votes by family" });
    const t = (name: string) => cells(tableRow(name, "Votes by family"));
    expect(t("Interest rates")).toEqual(["neutral", "0.30", "the series disagree, so the family stays neutral"]);
    expect(t("US dollar")).toEqual(["bullish", "0.25", "every series that could be read points the same way"]);
    expect(t("Fed policy")).toEqual(["bullish", "0.20", "every series that could be read points the same way"]);
    expect(t("Data surprises")).toEqual(["bearish", "0.25", "net of 2 releases: 0 bullish, 2 bearish, 0 neutral"]);
  });

  it("lists the data points behind each factor, with their period and source", async () => {
    boot("/macro");
    const list = await screen.findByRole("list", { name: "Data behind US 10-year real yield (inflation-indexed Treasury)" });
    expect([...list.querySelectorAll("li")].map(asText)).toEqual([
      "US 10-year real yield (inflation-indexed Treasury), 2026-10-29: 1.95 % a year (SYNTHETIC test data (not FRED))",
      "US 10-year real yield (inflation-indexed Treasury), 2026-11-29: 1.8 % a year (SYNTHETIC test data (not FRED))",
    ]);
    expect(screen.getByText(/CPI m\/m was released on 2026-11-28 12:00 UTC: actual 0.4 and forecast 0.3 \(% m\/m\)\. It came in above the forecast by 0.1\. This reads bearish for gold\./)).toBeTruthy();
  });

  it("keeps the VIX as context and says it does not vote", async () => {
    boot("/macro");
    const context = await screen.findByRole("region", { name: "Context" });
    expect(asText(context)).toContain("The VIX was 18.4 on 2026-11-29, against 16.2 on 2026-10-29. Shown for context only: it does not vote.");
    expect(asText(context)).toContain("context only");
  });

  it("lists what no provider supplies as unavailable, with the reason, and fills in nothing", async () => {
    boot("/macro");
    const list = await screen.findByRole("list", { name: "Factors that could not be read" });
    const items = [...list.querySelectorAll("li")].map(asText);
    expect(items).toEqual([
      "DXY (ICE US Dollar Index)FRED does not carry the ICE DXY and no other provider is configured.",
      "Geopolitical developmentsNo news provider is configured. Nothing is written in its place.",
      "Gold-related newsNo news provider is configured. Nothing is written in its place.",
      "Central-bank gold demandNo data provider for it is configured.",
    ]);
  });
});

describe("Macro: the news restriction and what is coming", () => {
  it("shows a clear window with the settings, the next release and how far the calendar reaches", async () => {
    boot("/macro");
    await screen.findByText("No matching release is inside its window now.");
    expect(rowsOf("News restriction")).toEqual({
      Window: "30 min before to 30 min after",
      "Impact levels": "high",
      "Next matching release": `Nonfarm payrolls, ${fmtIsoLocal("2026-12-01T18:00:00Z")}`,
      "Calendar covers until": fmtIsoLocal("2026-12-06T12:00:00Z"),
    });
    expect(asText(screen.getByRole("heading", { name: "News restriction" }).closest("section")?.querySelector("p"))).toContain("clear");
  });

  it("shows a restricted window with the release inside it and when it ends", async () => {
    boot("/macro", routesFor("working_", { "GET /api/macro/restriction": reply(macro.window_restriction) }));
    const list = await screen.findByRole("list", { name: "Releases inside their window" });
    expect([...list.querySelectorAll("li")].map(asText)).toEqual([`Nonfarm payrolls at ${fmtIsoLocal("2026-12-01T18:00:00Z")} (high impact)`]);
    expect(rowsOf("News restriction")["Restricted until"]).toBe(fmtIsoLocal("2026-12-01T18:30:00Z"));
    expect(tile("News restriction").getByText("restricted")).toBeTruthy();
  });

  it("lists the coming releases with their forecast, or says there is none in the file", async () => {
    boot("/macro");
    const list = await screen.findByRole("list", { name: "Upcoming releases" });
    expect([...list.querySelectorAll("li")].map(asText)).toEqual([
      `Nonfarm payrolls${fmtIsoLocal("2026-12-01T18:00:00Z")}, ${fmtIsoUtc("2026-12-01T18:00:00Z")}, forecast 180 thousand`,
    ]);
  });
});

describe("Macro: the calendar", () => {
  it("states where the calendar came from and when its file was last written", async () => {
    boot("/macro");
    await screen.findByRole("table", { name: "Releases" });
    expect(rowsOf("Economic calendar")).toEqual({
      Source: "SYNTHETIC calendar file (not a real calendar)",
      "File last written": `${fmtIsoLocal("2026-11-30T12:00:00Z")}, ${fmtIsoUtc("2026-11-30T12:00:00Z")}`,
    });
    expect(screen.getByText("Calendar current")).toBeTruthy();
  });

  it("shows actual, forecast and previous with their unit, and never fills a gap", async () => {
    boot("/macro");
    await screen.findByRole("table", { name: "Releases" });
    const row = (name: string) => cells(tableRow(name, "Releases"));
    expect(row("CPI m/m")).toEqual([`${fmtIsoLocal("2026-11-28T12:00:00Z")}${fmtIsoUtc("2026-11-28T12:00:00Z")}`, "high", "0.4 % m/m", "0.3 % m/m", "0.2 % m/m", "above the forecast"]);
    expect(row("Unemployment rate")[2]).toBe("4.2 %");
    expect(row("Unemployment rate")[5]).toBe("below the forecast");
    // released, but the file has no actual: it says so
    expect(row("Retail sales m/m").slice(1)).toEqual(["medium", "not in the file", "0.2 % m/m", "0.1 % m/m", "no actual in the file"]);
    // not released yet
    expect(row("Nonfarm payrolls").slice(1)).toEqual(["high", "not released", "180 thousand", "150 thousand", "not released yet"]);
    expect(row("Housing starts").slice(1)).toEqual(["low", "not released", "1.3 million", "1.2 million", "not released yet"]);
  });

  it("has one row per release in the window and says how many of the file's releases it shows", async () => {
    boot("/macro");
    await screen.findByRole("table", { name: "Releases" });
    expect(within(screen.getByRole("table", { name: "Releases" })).getAllByRole("row")).toHaveLength(7);
    expect(screen.getByText(/^6 of 6 releases,/)).toBeTruthy();
  });
});

describe("Macro: the series", () => {
  it("shows each series' latest and previous values with their dates, the change and the source", async () => {
    boot("/macro");
    await screen.findByRole("table", { name: "Series" });
    const row = (name: string) => cells(tableRow(name, "Series"));
    expect(row("US 10-year real yield")).toEqual([
      "1.82026-11-29",
      "1.952026-10-29",
      "-0.15",
      "●current",
      `SYNTHETIC test data (not FRED)checked ${fmtIsoLocal("2026-11-30T12:00:00Z")}`,
    ]);
    expect(row("Nonfarm payrolls")[0]).toBe("159,2502026-10-26");
    expect(row("Nonfarm payrolls")[2]).toBe("+150");
    expect(row("VIX")[2]).toBe("+2.2");
  });

  it("says the broad dollar index is not the ICE DXY", async () => {
    boot("/macro");
    await screen.findByRole("table", { name: "Series" });
    expect(asText(tableRow("Broad US dollar index", "Series"))).toContain("It is not the ICE DXY, which FRED does not carry.");
  });

  it("explains why each series matters, in general terms", async () => {
    boot("/macro");
    await screen.findByRole("table", { name: "Series" });
    expect(asText(tableRow("US 10-year real yield", "Series"))).toContain("the most-watched rate for gold");
  });
});

describe("Macro: what is not provided", () => {
  it("lists the topics no provider supplies, with the reason, below the data", async () => {
    boot("/macro");
    const list = await screen.findByRole("list", { name: "Topics with no data provider" });
    expect([...list.querySelectorAll("li")].map(asText)).toEqual([
      "DXY (ICE US Dollar Index)FRED does not carry the ICE DXY and no other provider is configured.",
      "Geopolitical developmentsNo news provider is configured. Nothing is written in its place.",
      "Gold-related newsNo news provider is configured. Nothing is written in its place.",
      "Central-bank gold demandNo data provider for it is configured.",
    ]);
  });
});

describe("Macro: the FRED notice", () => {
  it("shows the required wording and a link to the terms, which opens safely", async () => {
    boot("/macro");
    const note = await screen.findByText(/This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St\. Louis\./);
    expect(note.textContent).toContain("Terms of use");
    const link = within(note).getByRole("link", { name: "Terms of use" });
    expect(link.getAttribute("href")).toBe("https://fred.stlouisfed.org/docs/api/terms_of_use.html");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(link.getAttribute("target")).toBe("_blank");
  });

  it("is not shown when no provider is configured", async () => {
    boot("/macro", routesFor("none_"));
    await screen.findByRole("table", { name: "Series" });
    expect(screen.queryByText(/uses the FRED/)).toBeNull();
    expect(screen.queryByRole("link", { name: "Terms of use" })).toBeNull();
  });
});

describe("Macro: when things are missing", () => {
  it("a fresh install shows every value as unavailable, with the backend's reason, and invents nothing", async () => {
    boot("/macro", routesFor("none_"));
    await screen.findByRole("table", { name: "Series" });
    const rows = within(screen.getByRole("table", { name: "Series" })).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(12);
    for (const row of rows) {
      const c = cells(row);
      expect(c[0]).toBe("Unavailable");
      expect(c[1]).toBe("Unavailable");
      expect(c[2]).toBe("Unavailable");
      expect(c[3]).toBe("○unavailableno macro data provider is configured (set GT_MACRO_PROVIDER)");
      expect(c[4]).toBe("No source");
    }
    expect(screen.getByText("No data provider is configured")).toBeTruthy();
    expect(rowsOf("Macro bias")).toMatchObject({ Score: "Not enough data", "Families that voted": "0 of 4" });
    expect(rowsOf("Macro bias")["Bias for gold"]).toContain("not enough data");
    expect(screen.getByText("There is no calendar to show. Nothing is filled in.")).toBeTruthy();
    expect(screen.getByText("The calendar is unavailable, so the upcoming releases are not known.")).toBeTruthy();
    expect(rowsOf("Economic calendar")).toMatchObject({ Source: "None", "File last written": "Not known" });
    expect(rowsOf("News restriction")["Calendar covers until"]).toBe("No calendar");
  });

  it("an unknown restriction says that unknown is not clear", async () => {
    boot("/macro", routesFor("none_"));
    await screen.findByText(/Unknown is not clear/);
    expect(tile("News restriction").getByText("unknown")).toBeTruthy();
    expect(screen.queryByText("clear")).toBeNull();
  });

  it("a stale series is shown with its old value and the reason, and an unavailable one has no value", async () => {
    boot("/macro", routesFor("partial_"));
    await screen.findByRole("table", { name: "Series" });
    expect(cells(tableRow("VIX", "Series")).slice(0, 4)).toEqual(["18.42026-08-22", "16.22026-07-22", "+2.2", "◐staleSYNTHETIC: the newest value is 100 days old"]);
    expect(cells(tableRow("US 2-year", "Series")).slice(0, 4)).toEqual(["Unavailable", "Unavailable", "Unavailable", "○unavailableSYNTHETIC: this series was left out on purpose"]);
    expect(cells(tableRow("PPI", "Series"))[0]).toBe("Unavailable");
    expect(rowsOf("Macro bias")).toMatchObject({ Score: "+0.60", "Families that voted": "3 of 4" });
    expect(rowsOf("Macro bias")["Bias for gold"]).toContain("bullish");
  });

  it("a stale calendar says so, lists the rows it could not read, and the restriction is unknown", async () => {
    boot("/macro", routesFor("partial_"));
    await screen.findByText("Calendar stale");
    expect(screen.getByText("the file was last written 12 days ago (the limit is 7)")).toBeTruthy();
    expect(screen.getByText("2 rows of the file could not be read")).toBeTruthy();
    const list = screen.getByRole("list", { name: "Rejected rows" });
    expect([...list.querySelectorAll("li")].map(asText)).toEqual([
      "Line 7: impact 'huge' must be high, medium or low",
      "Line 9: release_time_utc '2026-12-10 13:30' has no time zone: add Z for UTC or an offset like +05:30",
    ]);
    expect(screen.getByText("No release in the file falls inside this window.")).toBeTruthy();
    expect(await tile("News restriction").findByText(/The calendar is stale: the file was last written 12 days ago/)).toBeTruthy();
    expect(tile("News restriction").getByText("unknown")).toBeTruthy();
  });

  it("when the backend cannot answer, the tile says so and shows no old numbers", async () => {
    boot("/macro", routesFor("working_", { "GET /api/macro/bias": reply({ detail: "macro is down" }, 503) }));
    await screen.findByRole("table", { name: "Series" });
    await waitFor(() => expect(tile("Macro bias").getByRole("alert")).toBeTruthy());
    expect(screen.queryByRole("table", { name: "Votes by family" })).toBeNull();
    expect(screen.getByRole("table", { name: "Series" })).toBeTruthy();
  });

  it("a reply that contradicts itself is an error, not something the page repairs", async () => {
    const broken = JSON.parse(JSON.stringify(macro.working_series)) as { series: { latest: unknown; state: string; reason: string | null }[] };
    broken.series[0]!.state = "unavailable";
    broken.series[0]!.reason = "left out";
    boot("/macro", routesFor("working_", { "GET /api/macro/series": reply(broken) }));
    await waitFor(() => expect(tile("Yields, the dollar and economic data").getByRole("alert").textContent).toContain("unavailable series carries values"));
    expect(screen.queryByRole("table", { name: "Series" })).toBeNull();
  });

  it("makes a link only from a plain https address", async () => {
    const odd = JSON.parse(JSON.stringify(macro.working_series)) as { series: { source_url: string | null }[] };
    odd.series[0]!.source_url = "javascript:alert(1)";
    odd.series[1]!.source_url = "https://example.invalid/series/us10y";
    boot("/macro", routesFor("working_", { "GET /api/macro/series": reply(odd) }));
    await screen.findByRole("table", { name: "Series" });
    expect(within(tableRow("US 2-year", "Series")).queryByRole("link")).toBeNull();
    expect(within(tableRow("US 10-year Treasury", "Series")).getByRole("link").getAttribute("href")).toBe("https://example.invalid/series/us10y");
  });
});

describe("Macro: it only reads", () => {
  it("asks for the four macro endpoints with GET and no admin token", async () => {
    const backend = boot("/macro");
    await screen.findByRole("table", { name: "Series" });
    await screen.findByRole("table", { name: "Releases" });
    await screen.findByRole("table", { name: "Votes by family" });
    const macroCalls = backend.calls.filter((c) => c.path.startsWith("/api/macro"));
    expect(new Set(macroCalls.map((c) => c.path.split("?")[0]))).toEqual(
      new Set(["/api/macro/series", "/api/macro/calendar", "/api/macro/bias", "/api/macro/restriction"]),
    );
    for (const call of macroCalls) {
      expect(call.method).toBe("GET");
      expect(Object.keys(call.headers).map((h) => h.toLowerCase())).not.toContain("x-admin-token");
    }
    expect(backend.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  it("has no button or form: there is nothing to press", async () => {
    boot("/macro");
    await screen.findByRole("table", { name: "Series" });
    const main = screen.getByRole("heading", { level: 1, name: "Macro" }).closest("div");
    expect(main?.querySelectorAll("button, form, input, select, textarea")).toHaveLength(0);
  });
});
