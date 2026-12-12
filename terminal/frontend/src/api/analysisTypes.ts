// What the three analysis endpoints send (goldterm/api/analysis.py), checked at runtime. Field names are the
// wire names of goldterm/analysis on purpose. A value the backend cannot compute yet is null here and stays
// null: nothing in this file turns a missing number into zero. A reply whose parts contradict each other is an
// error, not something the dashboard repairs.
import { ContractError, bool, get, int, list, nullable, num, oneOf, rec, str, type Parser, type Rec } from "../lib/expect";
import { TIMEFRAMES, type Timeframe } from "./types";

export const SIDES = ["high", "low"] as const;
export type Side = (typeof SIDES)[number];

export const BREAK_KINDS = ["BOS", "CHoCH"] as const;
export type BreakKind = (typeof BREAK_KINDS)[number];

/** The way a structure break or a breakout went. */
export const DIRECTIONS = ["up", "down"] as const;
export type Direction = (typeof DIRECTIONS)[number];

/** The lean of a fair value gap, an order block or a setup. */
export const LEANS = ["bullish", "bearish"] as const;
export type Lean = (typeof LEANS)[number];

export const ZONES = ["premium", "discount", "equilibrium"] as const;
export type Zone = (typeof ZONES)[number];

export const VOLATILITY = ["expansion", "contraction", "normal"] as const;
export type Volatility = (typeof VOLATILITY)[number];

export const STRUCTURE_STATES = ["bullish", "bearish", "consolidation"] as const;
export type StructureState = (typeof STRUCTURE_STATES)[number];

export const BIASES = ["bullish", "bearish", "neutral", "insufficient_data"] as const;
export type Bias = (typeof BIASES)[number];

export const SETUP_STATUSES = ["unavailable", "none", "awaiting_confirmation", "confirmed"] as const;
export type SetupStatus = (typeof SETUP_STATUSES)[number];

export const REPLY_STATUSES = ["ok", "insufficient_data"] as const;
export type ReplyStatus = (typeof REPLY_STATUSES)[number];

const nn = nullable(num);

// ---- pieces shared by the replies ------------------------------------------------------------

export interface Swing {
  index: number;
  time: number;
  price: number;
  confirmed_at: number;
}

function parseSwing(v: unknown, at: string): Swing {
  const o = rec(v, at);
  return {
    index: get(o, "index", int, at),
    time: get(o, "time", int, at),
    price: get(o, "price", num, at),
    confirmed_at: get(o, "confirmed_at", int, at),
  };
}

export interface StructureBreak {
  kind: BreakKind;
  direction: Direction;
  index: number;
  time: number;
  level: number;
  swing_index: number;
  bars_ago: number;
}

function parseBreak(v: unknown, at: string): StructureBreak {
  const o = rec(v, at);
  return {
    kind: get(o, "kind", oneOf(BREAK_KINDS), at),
    direction: get(o, "direction", oneOf(DIRECTIONS), at),
    index: get(o, "index", int, at),
    time: get(o, "time", int, at),
    level: get(o, "level", num, at),
    swing_index: get(o, "swing_index", int, at),
    bars_ago: get(o, "bars_ago", int, at),
  };
}

export interface AsOf {
  index: number;
  time: number;
  close_time: number | null;
}

function parseAsOf(v: unknown, at: string): AsOf {
  const o = rec(v, at);
  return { index: get(o, "index", int, at), time: get(o, "time", int, at), close_time: get(o, "close_time", nullable(int), at) };
}

export interface PriorLevels {
  previous_day_high: number | null;
  previous_day_low: number | null;
  previous_week_high: number | null;
  previous_week_low: number | null;
  day_candle_open: number | null;
  days_back: number | null;
  week_candles: number;
  week_first_candle_open: number | null;
}

function parseLevels(v: unknown, at: string): PriorLevels {
  const o = rec(v, at);
  return {
    previous_day_high: get(o, "previous_day_high", nn, at),
    previous_day_low: get(o, "previous_day_low", nn, at),
    previous_week_high: get(o, "previous_week_high", nn, at),
    previous_week_low: get(o, "previous_week_low", nn, at),
    day_candle_open: get(o, "day_candle_open", nullable(int), at),
    days_back: get(o, "days_back", nullable(int), at),
    week_candles: get(o, "week_candles", int, at),
    week_first_candle_open: get(o, "week_first_candle_open", nullable(int), at),
  };
}

/** The settings echoed back by the backend: every value is a number or a list of numbers. */
const parseParameters: Parser<Record<string, number | number[]>> = (v, at) => {
  const o = rec(v, at);
  const out: Record<string, number | number[]> = {};
  for (const [key, value] of Object.entries(o)) out[key] = Array.isArray(value) ? list(num)(value, `${at}.${key}`) : num(value, `${at}.${key}`);
  return out;
};

/** The head every reply of a single timeframe starts with. */
interface Head {
  symbol: string;
  timeframe: Timeframe;
  bars_used: number;
  assumed_offset_bars: number;
  status: ReplyStatus;
  warnings: string[];
}

function parseHead(o: Rec, at: string): Head {
  return {
    symbol: get(o, "symbol", str, at),
    timeframe: get(o, "timeframe", oneOf(TIMEFRAMES), at),
    bars_used: get(o, "bars_used", int, at),
    assumed_offset_bars: get(o, "assumed_offset_bars", int, at),
    status: get(o, "status", oneOf(REPLY_STATUSES), at),
    warnings: get(o, "warnings", list(str), at),
  };
}

function agree(status: ReplyStatus, body: unknown, at: string, what: string): void {
  if ((status === "ok") !== (body !== null)) throw new ContractError(`${at}: status "${status}" does not match the ${what} that came with it`);
}

// ---- GET /api/analysis/{timeframe} -----------------------------------------------------------

export interface FairValueGap {
  direction: Lean;
  formed_at: number;
  time: number;
  top: number;
  bottom: number;
  size: number;
  touched: boolean;
}

export interface OrderBlock {
  direction: Lean;
  formed_at: number;
  source_index: number;
  time: number;
  top: number;
  bottom: number;
  trigger: BreakKind;
  touched: boolean;
}

export interface SweepNow {
  side: Side;
  index: number;
  time: number;
  level: number;
  extent: number;
  count: number;
  of_equal_level: boolean;
  bars_ago: number;
}

export interface EqualLevelNow {
  side: Side;
  level: number;
  first_index: number;
  second_index: number;
  formed_at: number;
}

export interface DealingRange {
  high: number;
  low: number;
  equilibrium: number;
  position: number;
  zone: Zone;
}

export interface Structure {
  state: StructureState | null;
  pattern: string | null;
  trend: Lean | null;
  last_swing_high: Swing | null;
  last_swing_low: Swing | null;
  last_break: StructureBreak | null;
  recent_breaks: StructureBreak[];
  dealing_range: DealingRange | null;
  open_fair_value_gaps: FairValueGap[];
  open_order_blocks: OrderBlock[];
  recent_sweeps: SweepNow[];
  equal_levels: EqualLevelNow[];
}

function parseGap(v: unknown, at: string): FairValueGap {
  const o = rec(v, at);
  return {
    direction: get(o, "direction", oneOf(LEANS), at),
    formed_at: get(o, "formed_at", int, at),
    time: get(o, "time", int, at),
    top: get(o, "top", num, at),
    bottom: get(o, "bottom", num, at),
    size: get(o, "size", num, at),
    touched: get(o, "touched", bool, at),
  };
}

function parseBlock(v: unknown, at: string): OrderBlock {
  const o = rec(v, at);
  return {
    direction: get(o, "direction", oneOf(LEANS), at),
    formed_at: get(o, "formed_at", int, at),
    source_index: get(o, "source_index", int, at),
    time: get(o, "time", int, at),
    top: get(o, "top", num, at),
    bottom: get(o, "bottom", num, at),
    trigger: get(o, "trigger", oneOf(BREAK_KINDS), at),
    touched: get(o, "touched", bool, at),
  };
}

function parseSweepNow(v: unknown, at: string): SweepNow {
  const o = rec(v, at);
  return {
    side: get(o, "side", oneOf(SIDES), at),
    index: get(o, "index", int, at),
    time: get(o, "time", int, at),
    level: get(o, "level", num, at),
    extent: get(o, "extent", num, at),
    count: get(o, "count", int, at),
    of_equal_level: get(o, "of_equal_level", bool, at),
    bars_ago: get(o, "bars_ago", int, at),
  };
}

function parseEqualNow(v: unknown, at: string): EqualLevelNow {
  const o = rec(v, at);
  return {
    side: get(o, "side", oneOf(SIDES), at),
    level: get(o, "level", num, at),
    first_index: get(o, "first_index", int, at),
    second_index: get(o, "second_index", int, at),
    formed_at: get(o, "formed_at", int, at),
  };
}

function parseDealing(v: unknown, at: string): DealingRange {
  const o = rec(v, at);
  return {
    high: get(o, "high", num, at),
    low: get(o, "low", num, at),
    equilibrium: get(o, "equilibrium", num, at),
    position: get(o, "position", num, at),
    zone: get(o, "zone", oneOf(ZONES), at),
  };
}

function parseStructure(v: unknown, at: string): Structure {
  const o = rec(v, at);
  return {
    state: get(o, "state", nullable(oneOf(STRUCTURE_STATES)), at),
    pattern: get(o, "pattern", nullable(str), at),
    trend: get(o, "trend", nullable(oneOf(LEANS)), at),
    last_swing_high: get(o, "last_swing_high", nullable(parseSwing), at),
    last_swing_low: get(o, "last_swing_low", nullable(parseSwing), at),
    last_break: get(o, "last_break", nullable(parseBreak), at),
    recent_breaks: get(o, "recent_breaks", list(parseBreak), at),
    dealing_range: get(o, "dealing_range", nullable(parseDealing), at),
    open_fair_value_gaps: get(o, "open_fair_value_gaps", list(parseGap), at),
    open_order_blocks: get(o, "open_order_blocks", list(parseBlock), at),
    recent_sweeps: get(o, "recent_sweeps", list(parseSweepNow), at),
    equal_levels: get(o, "equal_levels", list(parseEqualNow), at),
  };
}

export interface Breakout {
  direction: Direction;
  index: number;
  time: number;
  level: number;
  bars_ago: number;
}

export interface FailedBreakout {
  direction: Direction;
  breakout_index: number;
  index: number;
  time: number;
  level: number;
  bars_ago: number;
}

export interface Regime {
  volatility: Volatility | null;
  atr_ratio: number | null;
  breakout: Breakout | null;
  failed_breakout: FailedBreakout | null;
}

function parseBreakout(v: unknown, at: string): Breakout {
  const o = rec(v, at);
  return {
    direction: get(o, "direction", oneOf(DIRECTIONS), at),
    index: get(o, "index", int, at),
    time: get(o, "time", int, at),
    level: get(o, "level", num, at),
    bars_ago: get(o, "bars_ago", int, at),
  };
}

function parseFailed(v: unknown, at: string): FailedBreakout {
  const o = rec(v, at);
  return {
    direction: get(o, "direction", oneOf(DIRECTIONS), at),
    breakout_index: get(o, "breakout_index", int, at),
    index: get(o, "index", int, at),
    time: get(o, "time", int, at),
    level: get(o, "level", num, at),
    bars_ago: get(o, "bars_ago", int, at),
  };
}

function parseRegime(v: unknown, at: string): Regime {
  const o = rec(v, at);
  return {
    volatility: get(o, "volatility", nullable(oneOf(VOLATILITY)), at),
    atr_ratio: get(o, "atr_ratio", nn, at),
    breakout: get(o, "breakout", nullable(parseBreakout), at),
    failed_breakout: get(o, "failed_breakout", nullable(parseFailed), at),
  };
}

export interface Indicators {
  /** One entry per period the backend computed, shortest first. */
  ema: { period: number; value: number | null }[];
  rsi: number | null;
  macd: { macd: number | null; signal: number | null; histogram: number | null };
  atr: { wilder: number | null; sma: number | null };
  bollinger: { middle: number | null; upper: number | null; lower: number | null; percent_b: number | null; bandwidth: number | null };
  stochastic: { k: number | null; d: number | null };
  adx: { adx: number | null; plus_di: number | null; minus_di: number | null };
  vwap: { value: number | null; applicable: boolean; basis: string | null };
}

function parseEmaValues(v: unknown, at: string): Indicators["ema"] {
  const o = rec(v, at);
  const out = Object.entries(o).map(([key, value]) => {
    if (!/^[1-9][0-9]*$/.test(key)) throw new ContractError(`${at}: "${key}" is not an EMA period`);
    return { period: Number(key), value: nn(value, `${at}.${key}`) };
  });
  return out.sort((a, b) => a.period - b.period);
}

function parseIndicators(v: unknown, at: string): Indicators {
  const o = rec(v, at);
  const macd = rec(o.macd, `${at}.macd`);
  const atr = rec(o.atr, `${at}.atr`);
  const b = rec(o.bollinger, `${at}.bollinger`);
  const s = rec(o.stochastic, `${at}.stochastic`);
  const a = rec(o.adx, `${at}.adx`);
  const w = rec(o.vwap, `${at}.vwap`);
  return {
    ema: parseEmaValues(o.ema, `${at}.ema`),
    rsi: get(o, "rsi", nn, at),
    macd: {
      macd: get(macd, "macd", nn, `${at}.macd`),
      signal: get(macd, "signal", nn, `${at}.macd`),
      histogram: get(macd, "histogram", nn, `${at}.macd`),
    },
    atr: { wilder: get(atr, "wilder", nn, `${at}.atr`), sma: get(atr, "sma", nn, `${at}.atr`) },
    bollinger: {
      middle: get(b, "middle", nn, `${at}.bollinger`),
      upper: get(b, "upper", nn, `${at}.bollinger`),
      lower: get(b, "lower", nn, `${at}.bollinger`),
      percent_b: get(b, "percent_b", nn, `${at}.bollinger`),
      bandwidth: get(b, "bandwidth", nn, `${at}.bollinger`),
    },
    stochastic: { k: get(s, "k", nn, `${at}.stochastic`), d: get(s, "d", nn, `${at}.stochastic`) },
    adx: {
      adx: get(a, "adx", nn, `${at}.adx`),
      plus_di: get(a, "plus_di", nn, `${at}.adx`),
      minus_di: get(a, "minus_di", nn, `${at}.adx`),
    },
    vwap: {
      value: get(w, "value", nn, `${at}.vwap`),
      applicable: get(w, "applicable", bool, `${at}.vwap`),
      basis: get(w, "basis", nullable(str), `${at}.vwap`),
    },
  };
}

export interface Snapshot {
  as_of: AsOf;
  bars_used: number;
  close: number;
  indicators: Indicators;
  structure: Structure;
  regime: Regime;
  parameters: Record<string, number | number[]>;
}

function parseSnapshot(v: unknown, at: string): Snapshot {
  const o = rec(v, at);
  return {
    as_of: parseAsOf(o.as_of, `${at}.as_of`),
    bars_used: get(o, "bars_used", int, at),
    close: get(o, "close", num, at),
    indicators: parseIndicators(o.indicators, `${at}.indicators`),
    structure: parseStructure(o.structure, `${at}.structure`),
    regime: parseRegime(o.regime, `${at}.regime`),
    parameters: parseParameters(o.parameters, `${at}.parameters`),
  };
}

export interface AnalysisReply extends Head {
  analysis: Snapshot | null;
}

export function parseAnalysis(v: unknown, at = "analysis"): AnalysisReply {
  const o = rec(v, at);
  const head = parseHead(o, at);
  const analysis = get(o, "analysis", nullable(parseSnapshot), at);
  agree(head.status, analysis, at, "analysis");
  return { ...head, analysis };
}

// ---- GET /api/analysis/{timeframe}/overlay ---------------------------------------------------

export interface OverlaySwing {
  kind: Side;
  time: number;
  price: number;
  confirmed_time: number;
}

export interface OverlayBreak {
  kind: BreakKind;
  direction: Direction;
  time: number;
  level: number;
  swing_time: number;
}

export interface OverlaySweep {
  side: Side;
  time: number;
  level: number;
  of_equal_level: boolean;
}

export interface OverlayRange {
  high: number;
  low: number;
  equilibrium: number;
  zone: Zone;
}

export interface OverlayEqual {
  side: Side;
  level: number;
}

export interface Overlay {
  /** Opening time (UTC seconds) of every candle analysed, oldest first. */
  times: number[];
  /** One entry per EMA period. `values` has one number per candle, null while the EMA cannot be computed yet. */
  ema: { period: number; values: (number | null)[] }[];
  swings: OverlaySwing[];
  breaks: OverlayBreak[];
  sweeps: OverlaySweep[];
  dealing_range: OverlayRange | null;
  equal_levels: OverlayEqual[];
  levels: PriorLevels | null;
}

function parseOverlayEma(v: unknown, at: string, count: number): Overlay["ema"] {
  const o = rec(v, at);
  const out = Object.entries(o).map(([key, values]) => {
    if (!/^[1-9][0-9]*$/.test(key)) throw new ContractError(`${at}: "${key}" is not an EMA period`);
    const parsed = list(nn)(values, `${at}.${key}`);
    if (parsed.length !== count) throw new ContractError(`${at}.${key}: ${parsed.length} values for ${count} candles`);
    return { period: Number(key), values: parsed };
  });
  return out.sort((a, b) => a.period - b.period);
}

function parseOverlayData(v: unknown, at: string): Overlay {
  const o = rec(v, at);
  const times = get(o, "times", list(int), at);
  for (let i = 1; i < times.length; i++) {
    if ((times[i] as number) <= (times[i - 1] as number)) throw new ContractError(`${at}.times: not in time order`);
  }
  return {
    times,
    ema: parseOverlayEma(o.ema, `${at}.ema`, times.length),
    swings: get(
      o,
      "swings",
      list((s, p) => {
        const r = rec(s, p);
        return {
          kind: get(r, "kind", oneOf(SIDES), p),
          time: get(r, "time", int, p),
          price: get(r, "price", num, p),
          confirmed_time: get(r, "confirmed_time", int, p),
        };
      }),
      at,
    ),
    breaks: get(
      o,
      "breaks",
      list((b, p) => {
        const r = rec(b, p);
        return {
          kind: get(r, "kind", oneOf(BREAK_KINDS), p),
          direction: get(r, "direction", oneOf(DIRECTIONS), p),
          time: get(r, "time", int, p),
          level: get(r, "level", num, p),
          swing_time: get(r, "swing_time", int, p),
        };
      }),
      at,
    ),
    sweeps: get(
      o,
      "sweeps",
      list((s, p) => {
        const r = rec(s, p);
        return {
          side: get(r, "side", oneOf(SIDES), p),
          time: get(r, "time", int, p),
          level: get(r, "level", num, p),
          of_equal_level: get(r, "of_equal_level", bool, p),
        };
      }),
      at,
    ),
    dealing_range: get(
      o,
      "dealing_range",
      nullable((d, p) => {
        const r = rec(d, p);
        return {
          high: get(r, "high", num, p),
          low: get(r, "low", num, p),
          equilibrium: get(r, "equilibrium", num, p),
          zone: get(r, "zone", oneOf(ZONES), p),
        };
      }),
      at,
    ),
    equal_levels: get(
      o,
      "equal_levels",
      list((e, p) => {
        const r = rec(e, p);
        return { side: get(r, "side", oneOf(SIDES), p), level: get(r, "level", num, p) };
      }),
      at,
    ),
    levels: get(o, "levels", nullable(parseLevels), at),
  };
}

export interface OverlayReply extends Head {
  overlay: Overlay | null;
}

export function parseOverlay(v: unknown, at = "overlay"): OverlayReply {
  const o = rec(v, at);
  const head = parseHead(o, at);
  const overlay = get(o, "overlay", nullable(parseOverlayData), at);
  agree(head.status, overlay, at, "overlay");
  if (overlay && overlay.times.length !== head.bars_used) {
    throw new ContractError(`${at}: ${overlay.times.length} candles analysed but bars_used says ${head.bars_used}`);
  }
  return { ...head, overlay };
}

// ---- GET /api/analysis/mtf -------------------------------------------------------------------

const vote: Parser<number> = (v, at) => {
  const n = int(v, at);
  if (n < -1 || n > 1) throw new ContractError(`${at}: expected -1, 0 or 1`);
  return n;
};

export interface FamilyVote {
  /** -1, 0 or 1. Null when the family had too little data to vote. */
  vote: number | null;
  members: Record<string, number>;
}

function parseFamily(v: unknown, at: string): FamilyVote {
  const o = rec(v, at);
  const members: Record<string, number> = {};
  for (const [name, value] of Object.entries(rec(o.members, `${at}.members`))) members[name] = vote(value, `${at}.members.${name}`);
  return { vote: get(o, "vote", nullable(vote), at), members };
}

export interface MtfTimeframe {
  timeframe: Timeframe;
  role: string | null;
  weight: number;
  status: ReplyStatus;
  bars_used: number;
  as_of: AsOf | null;
  close: number | null;
  bias: Bias;
  score: number | null;
  families: { trend: FamilyVote; momentum: FamilyVote; structure: FamilyVote } | null;
  trend_strength: { adx: number | null; trending: boolean | null } | null;
  volatility: Volatility | null;
  structure: { state: StructureState | null; trend: Lean | null; last_break: StructureBreak | null } | null;
  premium_discount: Zone | null;
  /** Why the timeframe could not give a bias. */
  reason: string | null;
}

function parseMtfTimeframe(v: unknown, at: string): MtfTimeframe {
  const o = rec(v, at);
  const families = nullable(rec)(o.families, `${at}.families`);
  const strength = nullable(rec)(o.trend_strength, `${at}.trend_strength`);
  const structure = nullable(rec)(o.structure, `${at}.structure`);
  const out: MtfTimeframe = {
    timeframe: get(o, "timeframe", oneOf(TIMEFRAMES), at),
    role: get(o, "role", nullable(str), at),
    weight: get(o, "weight", num, at),
    status: get(o, "status", oneOf(REPLY_STATUSES), at),
    bars_used: get(o, "bars_used", int, at),
    as_of: get(o, "as_of", nullable(parseAsOf), at),
    close: get(o, "close", nn, at),
    bias: get(o, "bias", oneOf(BIASES), at),
    score: get(o, "score", nn, at),
    families: families && {
      trend: parseFamily(families.trend, `${at}.families.trend`),
      momentum: parseFamily(families.momentum, `${at}.families.momentum`),
      structure: parseFamily(families.structure, `${at}.families.structure`),
    },
    trend_strength: strength && {
      adx: get(strength, "adx", nn, `${at}.trend_strength`),
      trending: get(strength, "trending", nullable(bool), `${at}.trend_strength`),
    },
    volatility: get(o, "volatility", nullable(oneOf(VOLATILITY)), at),
    structure: structure && {
      state: get(structure, "state", nullable(oneOf(STRUCTURE_STATES)), `${at}.structure`),
      trend: get(structure, "trend", nullable(oneOf(LEANS)), `${at}.structure`),
      last_break: get(structure, "last_break", nullable(parseBreak), `${at}.structure`),
    },
    premium_discount: get(o, "premium_discount", nullable(oneOf(ZONES)), at),
    reason: get(o, "reason", nullable(str), at),
  };
  if ((out.status === "ok") !== (out.score !== null)) throw new ContractError(`${at}: status "${out.status}" does not match the score`);
  if (out.status === "ok" && out.families === null) throw new ContractError(`${at}.families: missing for a timeframe that has a bias`);
  return out;
}

export interface Conflict {
  higher: Timeframe;
  lower: Timeframe;
  higher_bias: Lean;
  lower_bias: Lean;
}

export interface Setup {
  timeframe: Timeframe;
  confirm_timeframe: Timeframe;
  lookback_bars: number;
  direction: Lean | null;
  sweep: { side: Side; time: number; level: number; extent: number; of_equal_level: boolean; bars_ago: number } | null;
  confirmation: { kind: BreakKind; direction: Direction; time: number; level: number } | null;
  status: SetupStatus;
}

function parseSetup(v: unknown, at: string): Setup {
  const o = rec(v, at);
  return {
    timeframe: get(o, "timeframe", oneOf(TIMEFRAMES), at),
    confirm_timeframe: get(o, "confirm_timeframe", oneOf(TIMEFRAMES), at),
    lookback_bars: get(o, "lookback_bars", int, at),
    direction: get(o, "direction", nullable(oneOf(LEANS)), at),
    sweep: get(
      o,
      "sweep",
      nullable((s, p) => {
        const r = rec(s, p);
        return {
          side: get(r, "side", oneOf(SIDES), p),
          time: get(r, "time", int, p),
          level: get(r, "level", num, p),
          extent: get(r, "extent", num, p),
          of_equal_level: get(r, "of_equal_level", bool, p),
          bars_ago: get(r, "bars_ago", int, p),
        };
      }),
      at,
    ),
    confirmation: get(
      o,
      "confirmation",
      nullable((c, p) => {
        const r = rec(c, p);
        return {
          kind: get(r, "kind", oneOf(BREAK_KINDS), p),
          direction: get(r, "direction", oneOf(DIRECTIONS), p),
          time: get(r, "time", int, p),
          level: get(r, "level", num, p),
        };
      }),
      at,
    ),
    status: get(o, "status", oneOf(SETUP_STATUSES), at),
  };
}

export interface MtfParameters {
  weights: Record<string, number>;
  bias_threshold: number;
  min_families: number;
  rsi_bull: number;
  rsi_bear: number;
  adx_trending: number;
}

export interface MtfReply {
  symbol: string;
  as_of: number | null;
  /** In the order the backend sent them, longest timeframe first. */
  timeframes: MtfTimeframe[];
  overall: { bias: Bias; score: number | null; agreement: number | null; timeframes_used: Timeframe[] };
  aligned: boolean;
  conflicts: Conflict[];
  setup: Setup;
  assessment: { code: string; text: string };
  levels: PriorLevels | null;
  warnings: string[];
  parameters: MtfParameters;
}

export function parseMtf(v: unknown, at = "multi-timeframe analysis"): MtfReply {
  const o = rec(v, at);
  const overall = rec(o.overall, `${at}.overall`);
  const assessment = rec(o.assessment, `${at}.assessment`);
  const parameters = rec(o.parameters, `${at}.parameters`);
  const weights: Record<string, number> = {};
  for (const [name, weight] of Object.entries(rec(parameters.weights, `${at}.parameters.weights`))) {
    weights[name] = num(weight, `${at}.parameters.weights.${name}`);
  }
  const timeframes = Object.entries(rec(o.timeframes, `${at}.timeframes`)).map(([name, record]) => {
    const parsed = parseMtfTimeframe(record, `${at}.timeframes.${name}`);
    if (parsed.timeframe !== name) throw new ContractError(`${at}.timeframes.${name}: the record is for ${parsed.timeframe}`);
    return parsed;
  });
  return {
    symbol: get(o, "symbol", str, at),
    as_of: get(o, "as_of", nullable(int), at),
    timeframes,
    overall: {
      bias: get(overall, "bias", oneOf(BIASES), `${at}.overall`),
      score: get(overall, "score", nn, `${at}.overall`),
      agreement: get(overall, "agreement", nn, `${at}.overall`),
      timeframes_used: get(overall, "timeframes_used", list(oneOf(TIMEFRAMES)), `${at}.overall`),
    },
    aligned: get(o, "aligned", bool, at),
    conflicts: get(
      o,
      "conflicts",
      list((c, p) => {
        const r = rec(c, p);
        return {
          higher: get(r, "higher", oneOf(TIMEFRAMES), p),
          lower: get(r, "lower", oneOf(TIMEFRAMES), p),
          higher_bias: get(r, "higher_bias", oneOf(LEANS), p),
          lower_bias: get(r, "lower_bias", oneOf(LEANS), p),
        };
      }),
      at,
    ),
    setup: parseSetup(o.setup, `${at}.setup`),
    assessment: { code: get(assessment, "code", str, `${at}.assessment`), text: get(assessment, "text", str, `${at}.assessment`) },
    levels: get(o, "levels", nullable(parseLevels), at),
    warnings: get(o, "warnings", list(str), at),
    parameters: {
      weights,
      bias_threshold: get(parameters, "bias_threshold", num, `${at}.parameters`),
      min_families: get(parameters, "min_families", int, `${at}.parameters`),
      rsi_bull: get(parameters, "rsi_bull", num, `${at}.parameters`),
      rsi_bear: get(parameters, "rsi_bear", num, `${at}.parameters`),
      adx_trending: get(parameters, "adx_trending", num, `${at}.parameters`),
    },
  };
}
