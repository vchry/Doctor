export interface TrailRule {
  breakeven_at_r: number;
  trail_bars: number;
}

export interface OptionGuide {
  underlying: string;
  option_type: string;
  strike: number | null;
  expiry: string | null;
  lot_size: number | null;
  trading_symbol: string | null;
  live_premium: number | null;
  approx_sl: number | null;
  assumed_delta: number;
  is_approximate: boolean;
  disclaimer: string;
}

export interface OosStats {
  trades?: number | null;
  win_rate?: number | null;
  expectancy_R?: number | null;
  profit_factor?: number | null;
}

export interface PaperTrade {
  entry_time: string;
  entry: number;
  exit_time: string;
  exit: number;
  reason: string;
  r_mult: number;
  net_pct: number;
}

export interface ManualTrade {
  taken: boolean;
  user_entry: number | null;
  user_exit: number | null;
  user_note: string;
  updated_at: string;
}

export interface SignalCardData {
  id: number;
  strategy: string;
  symbol: string;
  timeframe: string;
  side: "LONG" | "SHORT";
  signal_time: string;
  entry_trigger: number;
  entry_mode: string;
  stop: number;
  target: number;
  rr_target: number;
  trail: TrailRule | null;
  valid_until: string;
  max_slippage_pts: number;
  score: number;
  notes: string;
  status: string;
  hidden_reason: string | null;
  option_guide: OptionGuide | null;
  oos_stats: OosStats | null;
  paper_trade: PaperTrade | null;
  manual_trade: ManualTrade | null;
}

export interface CandleBar {
  time: number;
  iso: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface EngineStatus {
  market_open: boolean;
  data_source: string;
  data_status: string;
  login_status: string;
  last_candle_time: string | null;
  latest_candle_age_seconds: number | null;
  sleep_warning: boolean;
  last_error: string | null;
  server_time_ist: string;
}

export interface YearlyMetric {
  year: number;
  trades: number;
  total_R: number;
  expectancy_R: number;
  return_pct: number;
  profitable: boolean;
}

export interface WorstMonthMetric {
  month: string;
  trades: number;
  total_R: number;
}

export interface MetricsBlock {
  trades: number;
  win_rate: number | null;
  avg_win_R: number;
  avg_loss_R: number;
  expectancy_R: number;
  profit_factor: number | null;
  total_R: number;
  avg_cost_R: number;
  total_cost_R: number;
  return_pct: number;
  max_drawdown_pct: number;
  calmar_ratio: number | null;
  max_losing_streak: number;
  worst_month: WorstMonthMetric | null;
  yearly: YearlyMetric[];
  without_top_5_expectancy_R: number | null;
  without_top_5_total_R: number | null;
  equity_curve: number[];
  warnings: string[];
}

export interface BacktestResult {
  strategy: string;
  symbol: string;
  timeframe: string;
  all: MetricsBlock;
  in_sample: MetricsBlock;
  out_of_sample: MetricsBlock;
  oldest: MetricsBlock;
  middle: MetricsBlock;
  vault: MetricsBlock;
  rules_comparison: {
    baseline: MetricsBlock;
    with_daily_rules: MetricsBlock;
  };
  scorecard: {
    passed: boolean;
    profitable_years: number;
    total_years: number;
    checks: Record<string, boolean>;
  };
  passes_gate_1: boolean;
  trades: Array<{
    entry_time: string;
    exit_time: string;
    side: string;
    entry: number;
    stop: number;
    target: number;
    exit: number;
    reason: string;
    r_mult: number;
    net_pct: number;
    cost_r: number;
  }>;
}
