// These tests read the dashboard's own source. They guard what the dashboard must never be able to do,
// whatever the pages look like: arm live trading, keep the admin token anywhere but memory, or pull
// in the test doubles.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Tests run from the frontend folder (npm test), so the source is ./src.
const SRC = join(process.cwd(), "src");
const GENERATED = ["openapi.gen.ts"];

const files = (readdirSync(SRC, { recursive: true }) as string[])
  .filter((f) => /\.(ts|tsx)$/.test(f) && !GENERATED.some((g) => f.endsWith(g)))
  .map((f) => ({ file: f, text: readFileSync(join(SRC, f), "utf8") }));

describe("the dashboard source", () => {
  it("is the set of files these tests think it is", () => {
    expect(files.length).toBeGreaterThan(25);
    expect(files.some((f) => f.file.endsWith("Settings.tsx"))).toBe(true);
  });

  it("has no way to arm, request arming of, or disarm live trading", () => {
    for (const { file, text } of files) expect(text, file).not.toMatch(/safety\/live|request-arm|\/arm\b|disarm/i);
  });

  it("sends a mode only from the settings page, and offers only the three safe modes there", () => {
    for (const { file, text } of files) {
      if (file.endsWith("Settings.tsx") || file.endsWith("endpoints.ts")) continue;
      expect(text, file).not.toMatch(/setMode\(/);
    }
    const settings = files.find((f) => f.file.endsWith("Settings.tsx"))?.text ?? "";
    expect(settings).toMatch(/SAFE_MODES = \["analysis_only", "signal_only", "paper"\]/);
    expect(settings.match(/changeMode\(/g)).toHaveLength(1);
    const start = settings.indexOf("LIVE_MODES.map");
    const liveButtons = settings.slice(start, settings.indexOf("</div>", start));
    expect(liveButtons).toContain("disabled");
    expect(liveButtons).not.toContain("onClick");
  });

  it("never writes anything to browser storage, so the admin token lives in memory only", () => {
    for (const { file, text } of files) expect(text, file).not.toMatch(/localStorage|sessionStorage|document\.cookie|indexedDB/);
  });

  it("does not import the test doubles", () => {
    for (const { file, text } of files) expect(text, file).not.toMatch(/from ["'](\.\.?\/)+tests\//);
  });

  it("keeps TradingView's attribution logo on the chart, as the chart library's licence requires", () => {
    const chart = files.find((f) => f.file.endsWith("Chart.tsx"))?.text ?? "";
    expect(chart).toMatch(/attributionLogo:\s*true/);
    expect(chart).not.toMatch(/attributionLogo:\s*false/);
  });

  it("ships a licence notice for every library the bundle contains", () => {
    const pkg = JSON.parse(readFileSync(join(process.cwd(), "package.json"), "utf8")) as { dependencies: Record<string, string> };
    const notices = readFileSync(join(process.cwd(), "public", "THIRD-PARTY-NOTICES.txt"), "utf8");
    expect(Object.keys(pkg.dependencies).length).toBeGreaterThanOrEqual(3);
    for (const name of Object.keys(pkg.dependencies)) expect(notices, name).toContain(`\n${name} `);
    expect(notices).toContain("Copyright (c) 2025 TradingView, Inc. https://www.tradingview.com/");
  });

  it("reads the analysis with plain GET requests that carry no admin token", () => {
    const endpoints = files.find((f) => f.file.endsWith("endpoints.ts"))?.text ?? "";
    const lines = endpoints.split("\n").filter((l) => l.includes("/api/analysis"));
    expect(lines).toHaveLength(3);
    for (const line of lines) {
      expect(line).toMatch(/request\("GET", /);
      expect(line).not.toMatch(/token/i);
    }
    // a page that only shows the analysis has no reason to know the token
    const page = files.find((f) => f.file.endsWith("Analysis.tsx"))?.text ?? "";
    expect(page.length).toBeGreaterThan(0);
    expect(page).not.toMatch(/useAdminToken|X-Admin-Token/);
  });

  it("reads the macro data with plain GET requests that carry no admin token", () => {
    const endpoints = files.find((f) => f.file.endsWith("endpoints.ts"))?.text ?? "";
    const lines = endpoints.split("\n").filter((l) => l.includes("/api/macro"));
    expect(lines).toHaveLength(4);
    for (const line of lines) {
      expect(line).toMatch(/request\("GET", /);
      expect(line).not.toMatch(/token/i);
    }
    for (const name of ["Macro.tsx", "macroTypes.ts"]) {
      const text = files.find((f) => f.file.endsWith(name))?.text ?? "";
      expect(text.length, name).toBeGreaterThan(0);
      expect(text, name).not.toMatch(/useAdminToken|X-Admin-Token/);
    }
  });

  it("makes links only to plain https addresses, and never from markup the backend sends", () => {
    const page = files.find((f) => f.file.endsWith("Macro.tsx"))?.text ?? "";
    expect(page).toMatch(/safeHref/);
    expect(page).not.toMatch(/dangerouslySetInnerHTML|innerHTML/);
  });

  it("invents no numbers: nothing in the dashboard draws from a random source", () => {
    for (const { file, text } of files) expect(text, file).not.toMatch(/Math\.random|getRandomValues/);
  });

  it("talks to the backend only through the one request function", () => {
    for (const { file, text } of files) {
      if (file.endsWith("http.ts")) continue;
      expect(text, file).not.toMatch(/\bfetch\(|XMLHttpRequest|axios/);
    }
  });
});
