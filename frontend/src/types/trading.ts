export type ExecutionMode = 'PAPER'
export type CandleInterval =
  | 'ONE_MINUTE'
  | 'THREE_MINUTE'
  | 'FIVE_MINUTE'
  | 'TEN_MINUTE'
  | 'FIFTEEN_MINUTE'
  | 'THIRTY_MINUTE'
  | 'ONE_HOUR'
  | 'ONE_DAY'

export type SignalAction = 'BUY' | 'SELL' | 'HOLD'
export type AutomationRunState = 'RUNNING' | 'PAUSED' | 'KILLED'
export type AlertSeverity = 'INFO' | 'WARNING' | 'CRITICAL'

export interface ProviderMetadata {
  name: 'fixture' | 'angel_one'
  display_name: string
  read_only: true
  requires_credentials: boolean
  configured: boolean
}

export interface SessionStatus {
  as_of_utc: string
  as_of_ist: string
  session_date: string
  is_trading_day: boolean
  is_market_open: boolean
  is_pre_open: boolean
  holiday_name: string | null
  session_open_utc?: string | null
  session_close_utc?: string | null
  last_trading_day: string
  next_trading_day: string
}

export interface MarketDataStatus {
  provider: ProviderMetadata
  nse_session: SessionStatus
  counts: {
    instruments: number
    provider_mappings: number
    candles: number
    quotes: number
  }
}

export interface ProviderMapping {
  provider: string
  exchange_segment: string
  provider_token: string
  trading_symbol: string
  lot_size: number
  tick_size: string
  synced_at: string
}

export interface InstrumentItem {
  id: string
  symbol: string
  exchange: string
  name: string
  asset_class: string
  currency: string
  is_active: boolean
  active_mapping: ProviderMapping | null
}

export interface InstrumentListResponse {
  total: number
  limit: number
  offset: number
  items: InstrumentItem[]
}

export interface QuoteItem {
  symbol: string
  exchange: string
  provider: string
  ltp: string
  open?: string | null
  high?: string | null
  low?: string | null
  close?: string | null
  volume: number | null
  net_change: string | null
  percent_change: string | null
  source_timestamp: string | null
  fetched_at: string
  is_stale: boolean
  freshness_reason: string
}

export interface CandleBar {
  open_time: string
  close_time: string
  open: string
  high: string
  low: string
  close: string
  volume: number
  provider: string
}

export interface CandlesResponse {
  symbol: string
  exchange: string
  interval: string
  count: number
  freshness: {
    is_stale: boolean
    age_seconds: number | null
    reason: string
  }
  candles: CandleBar[]
}

export interface IndicatorSnapshot {
  symbol: string
  exchange: string
  interval: CandleInterval
  as_of_utc: string
  last_candle_open_time: string | null
  last_candle_close_time: string | null
  completed_candle_count: number
  excluded_incomplete_count: number
  last_close: string | null
  sma_fast: string | null
  sma_slow: string | null
  ema_fast: string | null
  ema_slow: string | null
  rsi: string | null
  macd: {
    macd_line: string
    signal_line: string
    histogram: string
  } | null
  atr: string | null
  volatility_annualized: string | null
  momentum_abs: string | null
  momentum_pct: string | null
  volume: {
    current_volume: number
    volume_sma: string | null
    relative_volume: string | null
    obv: number
  } | null
  relative_strength: {
    benchmark_symbol: string
    lookback_periods: number
    aligned_bars: number
    price_ratio: string
    symbol_return_pct: string
    benchmark_return_pct: string
    excess_return_pct: string
  } | null
  missing_indicators: string[]
}

export interface StrategyMetadata {
  strategy_id: string
  version: string
  name: string
  description: string
  is_experimental: true
  default_params: Record<string, unknown>
  config_hash: string
}

export interface ExplanationFactor {
  name: string
  observed: string
  condition: string
  passed: boolean
  weight: string
}

export interface SignalCandidate {
  id: string | null
  symbol: string
  exchange: string
  interval: CandleInterval
  strategy_id: string
  strategy_version: string
  config_hash: string
  is_experimental: true
  action: SignalAction
  status: 'ACTIVE' | 'EXPIRED' | 'INSUFFICIENT_DATA'
  confidence: string
  summary: string
  factors: ExplanationFactor[]
  as_of_utc: string
  candle_open_time: string | null
  candle_close_time: string | null
  expires_at: string | null
  reference_close: string | null
  atr_at_signal: string | null
  order_execution_enabled: false
}

export interface AIDecision {
  action: SignalAction
  reason: string
  provider: string
  model: string
  prompt_version: string
  policy_version: string
  strategy_id: string
  strategy_version: string
  quantity: string
  strategy_action: SignalAction
  strategy_config_hash: string
  snapshot: {
    as_of: string
    market_data_provider: 'fixture' | 'angel_one'
    technical: IndicatorSnapshot
    fundamentals: Array<{ id: string; source: string; text: string; published_at: string }>
    news: Array<{ id: string; source: string; text: string; published_at: string }>
    disclosures: Array<{ id: string; source: string; text: string; published_at: string }>
  }
  assessment: {
    action: SignalAction
    reasons: string[]
    evidence_ids: string[]
    uncertainty: number
    expires_at: string
  } | null
  expires_at: string | null
  cached: boolean
  risk_status: 'NOT_EVALUATED' | 'PASSED' | 'REJECTED'
  order_execution_enabled: false
}

export interface Holding {
  instrument_id: string
  symbol: string
  quantity: string
  reserved_shares: string
  available_shares: string
  average_cost: string
  cost_basis: string
  quote_price: string | null
  quote_fetched_at: string | null
  market_value: string
  unrealized_pnl: string
}

export interface Portfolio {
  execution_mode: 'PAPER'
  currency: 'INR'
  starting_capital: string
  available_cash: string
  reserved_cash: string
  realized_pnl: string
  unrealized_pnl: string
  equity: string
  positions: Holding[]
}

export interface LedgerEntry {
  sequence: number
  order_id: string | null
  fee: string
  tax: string
  request_id: string
  kind: string
  instrument_id: string | null
  price: string | null
  cash_delta: string
  reserved_cash_delta: string
  shares_delta: string
  reserved_shares_delta: string
  basis_delta: string
  realized_delta: string
  created_at: string
}

export interface OrderView {
  id: string
  client_order_id: string
  execution_mode: 'PAPER'
  currency: 'INR'
  instrument_id: string
  side: 'BUY' | 'SELL'
  order_type: 'MARKET' | 'LIMIT'
  limit_price: string | null
  quantity: string
  filled_quantity: string
  reserved_cash: string
  reserved_shares: string
  status: 'PENDING' | 'PARTIALLY_FILLED' | 'FILLED' | 'CANCELLED' | 'EXPIRED' | 'REJECTED'
  closed_reason: string | null
  created_at: string
  expires_at: string
}

export interface FillView {
  id: string
  order_id: string
  quote_id: string
  quantity: string
  price: string
  commission: string
  filled_at: string
}

export interface BacktestSummary {
  id: string
  created_at: string
  symbol: string
  fingerprint: string
}

export interface BacktestOutcome {
  account_id: string
  metrics: {
    ending_equity: string
    net_return_pct: string
    max_drawdown_pct: string
    turnover_pct: string
    closed_trades: number
    win_rate_pct: string | null
    average_profit: string | null
    average_loss: string | null
    expectancy: string | null
    fees: string
    taxes: string
  }
  curve: Array<{ at: string; equity: string; signal: string | null; rejected: string | null }>
  fills: Array<{
    at: string
    side: 'BUY' | 'SELL'
    quantity: string
    price: string
    fee: string
    tax: string
    realized_pnl: string
  }>
  excess_vs_cash_pct: string
  excess_vs_hold_pct: string
}

export interface BacktestReport extends BacktestSummary {
  inputs: {
    symbol: string
    exchange: string
    interval: CandleInterval
    start: string
    end: string
    provider: string
    capital: string
    lots: number
  }
  results: Record<string, BacktestOutcome>
}

export interface RiskSettingsView {
  execution_mode: 'PAPER'
  read_only_config: true
  kill_switch_enabled: boolean
  max_exposure_inr: string
  max_symbol_inr: string
  max_loss_inr: string
  max_positions: number
  fee_bps: number
  spread_bps: number
  slippage_bps: number
  lots_per_event: number
  quote_max_age_seconds: number
  daily_candle_max_age_days: number
  intraday_candle_max_age_seconds: number
  pending_order_max_age_minutes: number
  position_loss_alert_pct: string
  market_data_provider: string
  ai_provider: string
  ai_daily_budget_usd: string
  ai_research_enabled: boolean
  auto_execute_approved: boolean
  note: string
}

export interface AutomationStateView {
  state: AutomationRunState
  execution_mode: 'PAPER'
  kill_switch_enabled: boolean
  reason: string | null
  updated_by: string
  paused_at: string | null
  killed_at: string | null
  last_market_data_at: string | null
  last_cycle_at: string | null
  last_monitor_at: string | null
  last_daily_report_date: string | null
  updated_at: string
}

export interface AutomationJobView {
  id: string
  idempotency_key: string
  job_type: string
  status: 'PENDING' | 'RUNNING' | 'SUCCEEDED' | 'SKIPPED' | 'FAILED'
  execution_mode: 'PAPER'
  worker_name: string | null
  attempts: number
  scheduled_for: string
  started_at: string | null
  finished_at: string | null
  summary: Record<string, unknown>
  error_message: string | null
}

export interface WorkerHeartbeatView {
  worker_name: string
  role: 'worker' | 'beat' | 'api'
  hostname: string
  pid: number
  status: 'ONLINE' | 'DEGRADED' | 'OFFLINE'
  execution_mode: 'PAPER'
  last_heartbeat_at: string
  age_seconds: number
  metadata: Record<string, unknown>
}

export interface MonitoringAlertView {
  id: string
  alert_key: string
  severity: AlertSeverity
  category: string
  symbol: string | null
  message: string
  details: Record<string, unknown>
  acknowledged: boolean
  created_at: string
}

export interface DailyReportView {
  report_date: string
  timezone: string
  execution_mode: 'PAPER'
  generated_at: string
  summary: Record<string, unknown>
}

export interface AutomationStatusView {
  execution_mode: 'PAPER'
  automation_enabled: boolean
  ai_research_enabled: boolean
  auto_execute_approved: boolean
  timezone: string
  control: AutomationStateView
  redis: {
    connected: boolean
    detail: string
  }
  nse_session: SessionStatus
  workers: WorkerHeartbeatView[]
  active_alert_count: number
  recent_jobs: AutomationJobView[]
}

export interface FreshnessItem {
  instrument_id: string
  symbol: string
  exchange: string
  interval: string
  latest_candle_time: string | null
  candle_is_stale: boolean
  candle_freshness_reason: string
  latest_quote_time: string | null
  quote_is_stale: boolean
  quote_freshness_reason: string
}

export interface LiveStreamSnapshot {
  type: 'snapshot'
  timestamp: string
  execution_mode: 'PAPER'
  market_data_provider: 'fixture' | 'angel_one'
  is_demo_data: boolean
  automation: AutomationStatusView
  portfolio: Portfolio
  active_orders_count: number
  quotes: QuoteItem[]
}
