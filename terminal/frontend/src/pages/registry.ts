export interface PageDef {
  id: string;
  path: string;
  label: string;
  /** Stage that builds the backend this page needs. Null: the page is live today. */
  stage: number | null;
  needs: string;
  willShow: string[];
}

/** The thirteen pages of the original specification, in its order, and Analysis, which Stage 5 added after Live market. */
export const PAGES: PageDef[] = [
  { id: "overview", path: "/", label: "Overview", stage: null, needs: "", willShow: [] },
  { id: "market", path: "/market", label: "Live market", stage: null, needs: "", willShow: [] },
  { id: "analysis", path: "/analysis", label: "Analysis", stage: null, needs: "", willShow: [] },
  {
    id: "agent",
    path: "/agent",
    label: "AI agent",
    stage: 7,
    needs: "the Claude agent",
    willShow: [
      "Agent status, current analysis, market bias and the active strategy",
      "What the agent is doing right now",
      "Generated signals and trade proposals, with the reasons for every rejection",
      "Decision history",
      "A chat box for natural-language commands",
    ],
  },
  {
    id: "signals",
    path: "/signals",
    label: "Signals",
    stage: 8,
    needs: "the strategy engine",
    willShow: ["Active and past signals", "Entry, stop, target, direction and risk to reward", "Strategy, timeframe, evidence and status"],
  },
  {
    id: "positions",
    path: "/positions",
    label: "Open positions",
    stage: 10,
    needs: "the execution service",
    willShow: ["Real and simulated positions", "Position management for authorised users"],
  },
  {
    id: "macro",
    path: "/macro",
    label: "Macro",
    stage: 6,
    needs: "macro data providers",
    willShow: ["Economic calendar", "Yields and the dollar index", "Gold-related news", "The macroeconomic bias and the data behind it"],
  },
  {
    id: "strategies",
    path: "/strategies",
    label: "Strategy lab",
    stage: 8,
    needs: "the strategy engine",
    willShow: ["Configuring each strategy", "Comparing strategies side by side"],
  },
  {
    id: "backtests",
    path: "/backtests",
    label: "Backtesting",
    stage: 11,
    needs: "the backtesting engine",
    willShow: [
      "Choosing strategy, instrument, timeframe and period",
      "Transaction costs",
      "Running and comparing backtests",
      "Equity curves, drawdown curves and performance metrics",
    ],
  },
  {
    id: "risk",
    path: "/risk",
    label: "Risk",
    stage: 9,
    needs: "the independent risk engine",
    willShow: [
      "Daily risk used and the maximum permitted loss",
      "Current exposure and open-position risk",
      "Consecutive losses",
      "Trading restrictions and risk violations",
    ],
  },
  {
    id: "journal",
    path: "/journal",
    label: "Journal",
    stage: 11,
    needs: "the trade journal",
    willShow: ["Every trade", "Every AI decision record"],
  },
  {
    id: "analytics",
    path: "/analytics",
    label: "Analytics",
    stage: 11,
    needs: "recorded trades and backtest results",
    willShow: [
      "Win rate, profit factor and expectancy",
      "Sharpe and Sortino ratios and drawdown",
      "Average win and average loss",
      "Performance by session, strategy and timeframe",
    ],
  },
  { id: "logs", path: "/logs", label: "System logs", stage: null, needs: "", willShow: [] },
  { id: "settings", path: "/settings", label: "Settings", stage: null, needs: "", willShow: [] },
];
