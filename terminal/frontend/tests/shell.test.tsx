import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import openapi from "../src/api/openapi.json";
import { PAGES } from "../src/pages/registry";
import { boot, enterToken, goto, hello, push, socket, tile } from "./app";
import { FakeSocket } from "./helpers";

const nav = () => within(screen.getByRole("navigation", { name: "Pages" }));
const PLANNED = PAGES.filter((p) => p.stage !== null);
const SHARED = ["/api/health", "/api/safety", "/api/events", "/api/market/status", "/api/market/tick"];

describe("Navigation", () => {
  it("lists the fourteen pages in order and tells which ones wait for a later stage", () => {
    boot("/");
    const links = nav().getAllByRole("link");
    expect(links).toHaveLength(14);
    expect(links.map((l) => l.querySelector("span")?.textContent)).toEqual([
      "Overview",
      "Live market",
      "Analysis",
      "AI agent",
      "Signals",
      "Open positions",
      "Macro",
      "Strategy lab",
      "Backtesting",
      "Risk",
      "Journal",
      "Analytics",
      "System logs",
      "Settings",
    ]);
    const stages = Object.fromEntries(links.map((l) => [l.querySelector("span")?.textContent, l.textContent?.match(/Stage (\d+)/)?.[1] ?? null]));
    expect(stages).toMatchObject({ Overview: null, "Live market": null, Analysis: null, "System logs": null, Settings: null, "AI agent": "7", Macro: null, Risk: "9" });
  });

  it("marks the current page, and follows the address", async () => {
    boot("/");
    expect(nav().getByRole("link", { name: /Overview/ }).getAttribute("aria-current")).toBe("page");
    await goto("/logs");
    await waitFor(() => expect(nav().getByRole("link", { name: /System logs/ }).getAttribute("aria-current")).toBe("page"));
    expect(nav().getByRole("link", { name: /Overview/ }).getAttribute("aria-current")).toBeNull();
  });

  it("falls back to the overview for an address it does not know", () => {
    boot("/no-such-page");
    expect(nav().getByRole("link", { name: /Overview/ }).getAttribute("aria-current")).toBe("page");
    expect(tile("Execution")).toBeTruthy();
  });
});

describe("The status strip", () => {
  it("reports the mode, the broker, the market data and the stream from what the backend said", async () => {
    boot("/");
    const strip = within(screen.getByRole("list", { name: "System state" }));
    expect(await strip.findByText("Mode: paper")).toBeTruthy();
    expect(await strip.findByText("Broker: connected")).toBeTruthy();
    expect(strip.getByText("Market data: ok")).toBeTruthy();
    expect(strip.getByText("XAUUSD-VIP")).toBeTruthy();
    expect(strip.getByText("Activity stream: connecting")).toBeTruthy();
    await socket();
    push(hello());
    expect(await strip.findByText("Activity stream: live")).toBeTruthy();
  });
});

describe.each(PLANNED.map((p) => [p.label, p] as const))("%s page", (_label, page) => {
  it("says it is not available, names the stage that builds it, and shows no data", async () => {
    const backend = boot(page.path);
    expect(await screen.findByRole("heading", { level: 1, name: page.label })).toBeTruthy();
    expect(screen.getByRole("note").textContent).toBe(`Not availableNeeds ${page.needs} (Stage ${page.stage}).`);
    for (const item of page.willShow) expect(screen.getByText(item)).toBeTruthy();
    expect(screen.getByText(/Nothing on this page is sample data/)).toBeTruthy();
    const asked = new Set(backend.calls.map((c) => c.path.split("?")[0]));
    for (const path of asked) expect(SHARED, `${page.label} asked for ${path}`).toContain(path);
  });
});

describe("Everything the dashboard asks the backend for", () => {
  it("is an endpoint the backend declares, and looking at every page changes nothing on the server", async () => {
    const backend = boot("/");
    await screen.findByText("3762.9");
    await enterToken("tok", "/");
    await tile("Account").findByText("Balance");
    for (const page of PAGES) {
      await goto(page.path);
      await waitFor(() => expect(document.querySelector('nav a[aria-current="page"]')?.textContent).toContain(page.label));
    }
    const asked = new Set(backend.calls.map((c) => c.path.split("?")[0]));
    expect([...asked].sort()).toEqual([
      "/api/analysis/M15",
      "/api/analysis/mtf",
      "/api/events",
      "/api/health",
      "/api/macro/bias",
      "/api/macro/calendar",
      "/api/macro/restriction",
      "/api/macro/series",
      "/api/market/account",
      "/api/market/candles",
      "/api/market/status",
      "/api/market/symbol",
      "/api/market/tick",
      "/api/safety",
    ]);
    const declared = openapi.paths as unknown as Record<string, Record<string, unknown>>;
    // A path with a value in it (/api/analysis/M15) is declared as a template (/api/analysis/{timeframe}).
    const declaration = (path: string) =>
      declared[path] ?? Object.entries(declared).find(([template]) => new RegExp(`^${template.replace(/\{[^}]+\}/g, "[^/]+")}$`).test(path))?.[1];
    for (const call of backend.calls) {
      const path = call.path.split("?")[0] as string;
      expect(declaration(path)?.[call.method.toLowerCase()], `${call.method} ${path}`).toBeDefined();
    }
    expect(backend.calls.filter((c) => c.method !== "GET")).toEqual([]);
    expect(FakeSocket.instances.length).toBeGreaterThan(0);
    for (const s of FakeSocket.instances) expect(new URL(s.url).pathname).toBe("/ws/activity");
  });
});
