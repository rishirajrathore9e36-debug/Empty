// The macro parsers against replies of the real backend code (tests/macroReplies.json, written by
// scripts/record_macro_fixtures.py on SYNTHETIC data, not FRED data and not a real calendar). The values asserted
// here are read off those replies, so a parser that drops, renames or invents a field fails. The strictness tests
// break one thing at a time and expect a refusal.
import { describe, expect, it } from "vitest";
import { parseBiasReply, parseCalendarReply, parseRestrictionReply, parseSeriesReply } from "../src/api/macroTypes";
import { ContractError } from "../src/lib/expect";
import macro from "./macroReplies.json";

const copy = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
type Json = Record<string, any>;
const all = macro as Json;

describe("every recorded reply parses", () => {
  it.each(["none_", "working_", "partial_"])("%s replies", (prefix) => {
    expect(() => parseSeriesReply(all[`${prefix}series`])).not.toThrow();
    expect(() => parseCalendarReply(all[`${prefix}calendar`])).not.toThrow();
    expect(() => parseBiasReply(all[`${prefix}bias`])).not.toThrow();
    expect(() => parseRestrictionReply(all[`${prefix}restriction`])).not.toThrow();
  });
  it("the restricted reply parses", () => {
    expect(parseRestrictionReply(all.window_restriction)).toMatchObject({ state: "restricted", restricted_until: "2026-12-01T18:30:00Z" });
  });
});

describe("what the parsers keep", () => {
  it("series keep every value, the dates, the change, the history and the source", () => {
    const reply = parseSeriesReply(all.working_series);
    expect(reply.series.map((s) => s.id)).toEqual(["us2y", "us10y", "real10y", "dollar_broad", "vix", "fed_target_upper", "cpi", "core_cpi", "ppi", "nfp", "unemployment", "gdp"]);
    const real = reply.series.find((s) => s.id === "real10y")!;
    expect(real).toMatchObject({ state: "ok", latest: { period: "2026-11-29", value: 1.8 }, previous: { period: "2026-10-29", value: 1.95 }, change: -0.15, skipped_values: 0 });
    expect(real.history).toEqual([{ period: "2026-10-29", value: 1.95 }, { period: "2026-11-29", value: 1.8 }]);
    expect(reply.provider).toMatchObject({ name: "fred", terms_url: "https://fred.stlouisfed.org/docs/api/terms_of_use.html", refresh_seconds: 900 });
    expect(reply.not_provided.map((n) => n.id)).toEqual(["dxy", "geopolitics", "gold_news", "central_bank_demand"]);
  });

  it("an unavailable series keeps its reason and has no value, never a zero", () => {
    const reply = parseSeriesReply(all.none_series);
    for (const s of reply.series) {
      expect(s).toMatchObject({ state: "unavailable", latest: null, previous: null, change: null, history: [], fetched_at: expect.any(String) });
      expect(s.reason).toBe("no macro data provider is configured (set GT_MACRO_PROVIDER)");
    }
  });

  it("a stale series keeps its value and says why it is stale", () => {
    const vix = parseSeriesReply(all.partial_series).series.find((s) => s.id === "vix")!;
    expect(vix).toMatchObject({ state: "stale", latest: { value: 18.4 } });
    expect(vix.reason).toContain("100 days old");
  });

  it("calendar events keep actual, forecast, previous, unit, impact and the surprise", () => {
    const reply = parseCalendarReply(all.working_calendar);
    expect(reply.events.map((e) => [e.name, e.impact, e.actual, e.forecast, e.previous, e.unit, e.released, e.surprise])).toEqual([
      ["CPI m/m", "high", 0.4, 0.3, 0.2, "% m/m", true, "above"],
      ["Unemployment rate", "high", 4.2, 4.3, 4.3, "%", true, "below"],
      ["Retail sales m/m", "medium", null, 0.2, 0.1, "% m/m", true, null],
      ["Nonfarm payrolls", "high", null, 180, 150, "thousand", false, null],
      ["Fed rate decision", "high", null, 4.5, 4.5, "%", false, null],
      ["Housing starts", "low", null, 1.3, 1.2, "million", false, null],
    ]);
    expect(reply.calendar).toMatchObject({ state: "ok", data_timestamp: "2026-11-30T12:00:00Z", covers_until: "2026-12-06T12:00:00Z", rejected_total: 0 });
  });

  it("rejected rows keep their line numbers", () => {
    expect(parseCalendarReply(all.partial_calendar).calendar.rejected.map((r) => r.line)).toEqual([7, 9]);
  });

  it("the bias keeps the score, every family vote and every factor's data points", () => {
    const reply = parseBiasReply(all.working_bias);
    expect(reply).toMatchObject({ bias: "neutral", score: 0.2, voting: 4 });
    expect(reply.families.map((f) => [f.family, f.vote, f.weight])).toEqual([["rates", 0, 0.3], ["dollar", 1, 0.25], ["policy", 1, 0.2], ["surprises", -1, 0.25]]);
    expect(reply.factors.find((f) => f.id === "real10y_trend")!.points).toHaveLength(2);
    expect(reply.factors.filter((f) => f.direction === "unavailable").map((f) => f.id)).toEqual(["missing_dxy", "missing_geopolitics", "missing_gold_news", "missing_central_bank_demand"]);
    expect(reply.upcoming_events).toMatchObject({ hours: 72, impacts: ["high"], calendar_state: "ok" });
    expect(reply.upcoming_events.events.map((e) => e.name)).toEqual(["Nonfarm payrolls"]);
  });

  it("no data gives 'insufficient_data' with no score", () => {
    expect(parseBiasReply(all.none_bias)).toMatchObject({ bias: "insufficient_data", score: null, voting: 0 });
  });

  it("an unknown restriction keeps its reason and the window", () => {
    expect(parseRestrictionReply(all.partial_restriction)).toMatchObject({
      state: "unknown",
      window: { before_minutes: 30, after_minutes: 30, impacts: ["high"] },
      active: [],
      restricted_until: null,
    });
  });
});

describe("what the parsers refuse", () => {
  const series = () => copy(all.working_series) as Json;
  const calendar = () => copy(all.working_calendar) as Json;
  const bias = () => copy(all.working_bias) as Json;
  const restriction = () => copy(all.window_restriction) as Json;

  it("an unavailable series that carries a value", () => {
    const r = series();
    r.series[0].state = "unavailable";
    r.series[0].reason = "x";
    expect(() => parseSeriesReply(r)).toThrow(/unavailable series carries values/);
  });
  it("an unavailable series that gives no reason", () => {
    const r = copy(all.none_series) as Json;
    r.series[0].reason = null;
    expect(() => parseSeriesReply(r)).toThrow(/gives no reason/);
  });
  it("a current series with no values", () => {
    const r = series();
    r.series[0].latest = null;
    expect(() => parseSeriesReply(r)).toThrow(/has no values/);
  });
  it("a history that does not end at the latest value", () => {
    const r = series();
    r.series[0].history[1].value = 9;
    expect(() => parseSeriesReply(r)).toThrow(/history does not end at the latest value/);
  });
  it("a change without a previous value", () => {
    const r = series();
    r.series[0].previous = null;
    expect(() => parseSeriesReply(r)).toThrow(/change does not match/);
  });
  it("a stale series that gives no reason", () => {
    const r = copy(all.partial_series) as Json;
    r.series.find((s: Json) => s.state === "stale").reason = null;
    expect(() => parseSeriesReply(r)).toThrow(/stale series gives no reason/);
  });
  it("a number sent as text, a missing field and an unknown state", () => {
    const text = series();
    text.series[0].latest.value = "1.8";
    expect(() => parseSeriesReply(text)).toThrow(ContractError);
    const missing = series();
    delete missing.series[0].unit;
    expect(() => parseSeriesReply(missing)).toThrow(/unit: expected text/);
    const state = series();
    state.series[0].state = "fine";
    expect(() => parseSeriesReply(state)).toThrow(/unexpected value "fine"/);
  });
  it("a non-finite number", () => {
    const r = series();
    r.series[0].latest.value = null;
    expect(() => parseSeriesReply(r)).toThrow(ContractError);
  });

  it("a surprise that contradicts the figures", () => {
    const r = calendar();
    r.events[0].surprise = "below";
    expect(() => parseCalendarReply(r)).toThrow(/surprise contradicts/);
  });
  it("a surprise without both figures, and figures without a surprise", () => {
    const a = calendar();
    a.events[3].surprise = "above";
    expect(() => parseCalendarReply(a)).toThrow(/surprise does not match/);
    const b = calendar();
    b.events[0].surprise = null;
    expect(() => parseCalendarReply(b)).toThrow(/surprise does not match/);
  });
  it("an actual value on an event that has not happened", () => {
    const r = calendar();
    r.events[3].actual = 200;
    r.events[3].surprise = "above";
    expect(() => parseCalendarReply(r)).toThrow(/not been released has an actual/);
  });
  it("an unavailable calendar that lists events", () => {
    const r = calendar();
    r.calendar.state = "unavailable";
    r.calendar.reason = "x";
    expect(() => parseCalendarReply(r)).toThrow(/unavailable calendar lists events/);
  });
  it("more rejected rows listed than were counted", () => {
    const r = copy(all.partial_calendar) as Json;
    r.calendar.rejected_total = 1;
    expect(() => parseCalendarReply(r)).toThrow(/more rejected rows/);
  });
  it("an unknown impact", () => {
    const r = calendar();
    r.events[0].impact = "huge";
    expect(() => parseCalendarReply(r)).toThrow(/unexpected value "huge"/);
  });

  it("a score that does not match the bias", () => {
    const a = bias();
    a.score = null;
    expect(() => parseBiasReply(a)).toThrow(/score does not match the bias/);
    const b = copy(all.none_bias) as Json;
    b.score = 0.1;
    expect(() => parseBiasReply(b)).toThrow(/score does not match the bias/);
  });
  it("a voting count that does not match the families", () => {
    const r = bias();
    r.voting = 3;
    expect(() => parseBiasReply(r)).toThrow(/number of voting families/);
  });
  it("a vote that is not -1, 0 or 1", () => {
    const r = bias();
    r.families[0].vote = 2;
    expect(() => parseBiasReply(r)).toThrow(/vote must be/);
  });
  it("a family that names a factor that is not listed", () => {
    const r = bias();
    r.families[0].factors.push("nope");
    expect(() => parseBiasReply(r)).toThrow(/names a factor that is not listed/);
  });
  it("a factor with a direction and no data, or an unavailable one with data", () => {
    const a = bias();
    a.factors[0].points = [];
    expect(() => parseBiasReply(a)).toThrow(/no data behind it/);
    const b = bias();
    b.factors[b.factors.length - 1].points = [{ label: "x", period: "p", value: 1, unit: "", source: null }];
    expect(() => parseBiasReply(b)).toThrow(/unavailable factor carries data points/);
  });
  it("an unknown bias word", () => {
    const r = bias();
    r.bias = "very bullish";
    expect(() => parseBiasReply(r)).toThrow(/unexpected value/);
  });

  it("a restriction that is restricted with nothing active, or the reverse", () => {
    const a = restriction();
    a.active = [];
    expect(() => parseRestrictionReply(a)).toThrow(/state does not match/);
    const b = copy(all.partial_restriction) as Json;
    b.active = [{ name: "x", release_time: "2026-12-01T18:00:00Z", impact: "high" }];
    expect(() => parseRestrictionReply(b)).toThrow(/state does not match/);
  });
  it("a restriction with no end time", () => {
    const r = restriction();
    r.restricted_until = null;
    expect(() => parseRestrictionReply(r)).toThrow(/no end time/);
  });
  it("an unknown restriction state", () => {
    const r = restriction();
    r.state = "maybe";
    expect(() => parseRestrictionReply(r)).toThrow(/unexpected value "maybe"/);
  });
  it("a reply that is not an object", () => {
    for (const parse of [parseSeriesReply, parseCalendarReply, parseBiasReply, parseRestrictionReply]) {
      expect(() => parse([])).toThrow(/expected an object/);
      expect(() => parse(null)).toThrow(/expected an object/);
    }
  });
});
