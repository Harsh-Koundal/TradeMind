import { apiRequest } from './client'
import type {
  AIDecision,
  AutomationJobView,
  AutomationStateView,
  AutomationStatusView,
  BacktestReport,
  BacktestSummary,
  CandleInterval,
  CandlesResponse,
  DailyReportView,
  FillView,
  FreshnessItem,
  IndicatorSnapshot,
  InstrumentListResponse,
  LedgerEntry,
  MarketDataStatus,
  MonitoringAlertView,
  OrderView,
  Portfolio,
  QuoteItem,
  RiskSettingsView,
  SignalCandidate,
  StrategyMetadata,
} from '../types/trading'

export const tradingApi = {
  // Market Data
  getMarketDataStatus: () => apiRequest<MarketDataStatus>('/api/v1/market-data/status'),
  syncInstruments: (exchange = 'NSE') =>
    apiRequest<Record<string, unknown>>('/api/v1/market-data/instruments/sync', {
      method: 'POST',
      body: JSON.stringify({ exchange }),
    }),
  listInstruments: (q = '', limit = 100) =>
    apiRequest<InstrumentListResponse>(
      `/api/v1/market-data/instruments?limit=${limit}${q ? `&q=${encodeURIComponent(q)}` : ''}`,
    ),
  getQuotes: () => apiRequest<QuoteItem[]>('/api/v1/market-data/quotes?limit=100'),
  refreshQuotes: (symbols: string[], exchange = 'NSE') =>
    apiRequest<{ stored_count: number; quotes: QuoteItem[]; unfetched_symbols: string[] }>(
      '/api/v1/market-data/quotes/refresh',
      { method: 'POST', body: JSON.stringify({ symbols, exchange }) },
    ),
  getCandles: (symbol: string, interval: CandleInterval = 'ONE_DAY', limit = 180) =>
    apiRequest<CandlesResponse>(
      `/api/v1/market-data/candles?symbol=${encodeURIComponent(symbol)}&interval=${interval}&limit=${limit}`,
    ),
  syncCandles: (symbol: string, interval: CandleInterval, start: string, end: string) =>
    apiRequest<Record<string, unknown>>('/api/v1/market-data/candles/sync', {
      method: 'POST',
      body: JSON.stringify({ symbol, exchange: 'NSE', interval, start, end }),
    }),
  getFreshness: (interval: CandleInterval = 'ONE_DAY') =>
    apiRequest<FreshnessItem[]>(`/api/v1/market-data/freshness?interval=${interval}&limit=100`),

  // Research & AI
  listStrategies: () => apiRequest<StrategyMetadata[]>('/api/v1/research/strategies'),
  computeIndicators: (symbol: string, interval: CandleInterval = 'ONE_DAY') =>
    apiRequest<IndicatorSnapshot>('/api/v1/research/indicators', {
      method: 'POST',
      body: JSON.stringify({ symbol, exchange: 'NSE', interval }),
    }),
  listSignals: (limit = 50) =>
    apiRequest<SignalCandidate[]>(`/api/v1/research/signals?limit=${limit}`),
  evaluateStrategy: (strategyId: string, symbol: string, interval: CandleInterval = 'ONE_DAY') =>
    apiRequest<SignalCandidate>('/api/v1/research/signals/evaluate', {
      method: 'POST',
      body: JSON.stringify({ strategy_id: strategyId, symbol, exchange: 'NSE', interval, persist: true }),
    }),
  evaluateAiResearch: (
    symbol: string,
    strategyId: string,
    quantity: string,
    interval: CandleInterval = 'ONE_DAY',
  ) =>
    apiRequest<AIDecision>('/api/v1/research/ai', {
      method: 'POST',
      body: JSON.stringify({ symbol, exchange: 'NSE', strategy_id: strategyId, quantity, interval }),
    }),

  // Paper Portfolio
  getPortfolio: () => apiRequest<Portfolio>('/api/v1/portfolio'),
  getLedger: (limit = 100) => apiRequest<LedgerEntry[]>(`/api/v1/portfolio/ledger?limit=${limit}`),

  // Paper Orders & Fills
  listOrders: (limit = 100) => apiRequest<OrderView[]>(`/api/v1/orders?limit=${limit}`),
  submitOrder: (payload: {
    client_order_id: string
    instrument_id: string
    side: 'BUY' | 'SELL'
    order_type: 'MARKET' | 'LIMIT'
    quantity: string
    limit_price?: string
  }) =>
    apiRequest<OrderView>('/api/v1/orders', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  cancelOrder: (orderId: string) =>
    apiRequest<OrderView>(`/api/v1/orders/${orderId}/cancel`, { method: 'POST' }),
  processOrders: () => apiRequest<OrderView[]>('/api/v1/orders/process', { method: 'POST' }),
  getOrderFills: (orderId: string) => apiRequest<FillView[]>(`/api/v1/orders/${orderId}/fills`),

  // Backtests
  listBacktests: (limit = 30) => apiRequest<BacktestSummary[]>(`/api/v1/backtests?limit=${limit}`),
  getBacktest: (runId: string) => apiRequest<BacktestReport>(`/api/v1/backtests/${runId}`),
  runBacktest: (payload: {
    symbol: string
    exchange: string
    interval: CandleInterval
    start: string
    end: string
    lots: number
  }) =>
    apiRequest<BacktestReport>('/api/v1/backtests', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  replayBacktest: (runId: string) =>
    apiRequest<BacktestReport>(`/api/v1/backtests/${runId}/replay`, { method: 'POST' }),

  // Risk settings (read-only server config)
  getRiskSettings: () => apiRequest<RiskSettingsView>('/api/v1/risk/settings'),

  // Automation & Emergency Controls
  getAutomationStatus: () => apiRequest<AutomationStatusView>('/api/v1/automation/status'),
  pauseAutomation: (reason: string) =>
    apiRequest<AutomationStateView>('/api/v1/automation/pause', {
      method: 'POST',
      body: JSON.stringify({ reason, updated_by: 'dashboard' }),
    }),
  resumeAutomation: (reason: string, resetKillSwitch = false) =>
    apiRequest<AutomationStateView>('/api/v1/automation/resume', {
      method: 'POST',
      body: JSON.stringify({ reason, updated_by: 'dashboard', reset_kill_switch: resetKillSwitch }),
    }),
  triggerKillSwitch: (reason: string) =>
    apiRequest<AutomationStateView>('/api/v1/automation/kill-switch', {
      method: 'POST',
      body: JSON.stringify({ reason, updated_by: 'dashboard' }),
    }),
  listAlerts: (limit = 50) =>
    apiRequest<MonitoringAlertView[]>(`/api/v1/automation/alerts?limit=${limit}`),
  acknowledgeAlert: (alertId: string) =>
    apiRequest<MonitoringAlertView>(`/api/v1/automation/alerts/${alertId}/acknowledge`, {
      method: 'POST',
    }),
  listJobs: (limit = 50) =>
    apiRequest<AutomationJobView[]>(`/api/v1/automation/jobs?limit=${limit}`),
  listDailyReports: (limit = 30) =>
    apiRequest<DailyReportView[]>(`/api/v1/automation/reports/daily?limit=${limit}`),
  generateDailyReport: (force = true) =>
    apiRequest<DailyReportView>('/api/v1/automation/reports/daily/generate', {
      method: 'POST',
      body: JSON.stringify({ force }),
    }),
  runMarketDataNow: (force = true) =>
    apiRequest<AutomationJobView>('/api/v1/automation/run/market-data', {
      method: 'POST',
      body: JSON.stringify({ force }),
    }),
  runCycleNow: (force = true) =>
    apiRequest<AutomationJobView>('/api/v1/automation/run/cycle', {
      method: 'POST',
      body: JSON.stringify({ force }),
    }),
  runMonitorNow: (force = true) =>
    apiRequest<AutomationJobView>('/api/v1/automation/run/monitor', {
      method: 'POST',
      body: JSON.stringify({ force }),
    }),
  runRecoveryNow: () =>
    apiRequest<Record<string, unknown>>('/api/v1/automation/run/recover', { method: 'POST' }),
}
