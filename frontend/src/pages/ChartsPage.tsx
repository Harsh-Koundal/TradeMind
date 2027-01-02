import { useCallback, useEffect, useRef, useState } from 'react'
import { tradingApi } from '../api/trading'
import { CandlestickChart } from '../components/charts/CandlestickChart'
import { DemoDataBanner } from '../components/DemoDataBanner'
import { ErrorBanner } from '../components/ErrorBanner'
import { StatusBadge } from '../components/StatusBadge'
import type { CandleBar, CandleInterval, IndicatorSnapshot } from '../types/trading'
import { formatNum, formatPct } from '../utils/format'

interface ChartsPageProps {
  initialSymbol: string
  providerName: string
}

const DEFAULT_SYMBOLS = ['RELIANCE', 'TCS', 'INFY', 'HDFCBANK', 'ICICIBANK', 'SBIN', 'NIFTYBEES']
const INTERVALS: CandleInterval[] = [
  'ONE_DAY',
  'ONE_HOUR',
  'THIRTY_MINUTE',
  'FIFTEEN_MINUTE',
  'FIVE_MINUTE',
]

export function ChartsPage({ initialSymbol, providerName }: ChartsPageProps) {
  const [previousSymbol, setPreviousSymbol] = useState(initialSymbol)
  const [symbol, setSymbol] = useState(initialSymbol || 'RELIANCE')
  if (initialSymbol !== previousSymbol) {
    setPreviousSymbol(initialSymbol)
    setSymbol(initialSymbol || 'RELIANCE')
  }
  const [interval, setInterval] = useState<CandleInterval>('ONE_DAY')
  const [candles, setCandles] = useState<CandleBar[]>([])
  const [indicators, setIndicators] = useState<IndicatorSnapshot | null>(null)
  const [showEma9, setShowEma9] = useState(true)
  const [showEma21, setShowEma21] = useState(true)
  const [showSma20, setShowSma20] = useState(false)
  const [showVolume, setShowVolume] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const latestRequest = useRef(0)
  const load = useCallback((sym: string, iv: CandleInterval) => {
    const request = ++latestRequest.current
    return Promise.all([
      tradingApi.getCandles(sym, iv, 180),
      tradingApi.computeIndicators(sym, iv),
    ]).then(([cRes, indRes]) => {
      if (request !== latestRequest.current) return
      setError(null)
      setCandles(cRes.candles)
      setIndicators(indRes)
    }).catch((err: unknown) => {
      if (request !== latestRequest.current) return
      setCandles([])
      setIndicators(null)
      setError(err instanceof Error ? err.message : 'Unable to load chart data.')
    })
  }, [])

  useEffect(() => {
    void load(symbol, interval)
  }, [load, symbol, interval])

  const handleSync = async () => {
    setBusy(true)
    setError(null)
    try {
      const end = new Date()
      const start = new Date(end.getTime() - 120 * 24 * 60 * 60 * 1000)
      await tradingApi.syncCandles(symbol, interval, start.toISOString(), end.toISOString())
      await load(symbol, interval)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Candle sync failed.')
    } finally {
      setBusy(false)
    }
  }

  const metricRows = indicators
    ? [
        { label: 'Last Close', value: formatNum(indicators.last_close) },
        { label: 'EMA Fast (9)', value: formatNum(indicators.ema_fast) },
        { label: 'EMA Slow (21)', value: formatNum(indicators.ema_slow) },
        { label: 'SMA Fast (10)', value: formatNum(indicators.sma_fast) },
        { label: 'SMA Slow (20)', value: formatNum(indicators.sma_slow) },
        { label: 'RSI (14)', value: formatNum(indicators.rsi) },
        { label: 'MACD Line', value: formatNum(indicators.macd?.macd_line, 4) },
        { label: 'MACD Signal', value: formatNum(indicators.macd?.signal_line, 4) },
        { label: 'MACD Hist', value: formatNum(indicators.macd?.histogram, 4) },
        { label: 'ATR (14)', value: formatNum(indicators.atr) },
        {
          label: 'Volatility (Ann.)',
          value: indicators.volatility_annualized
            ? `${(Number(indicators.volatility_annualized) * 100).toFixed(2)}%`
            : '—',
        },
        { label: 'Momentum (ROC)', value: formatPct(indicators.momentum_pct) },
        { label: 'Rel. Volume', value: formatNum(indicators.volume?.relative_volume) },
        {
          label: 'Rel. Strength',
          value: indicators.relative_strength
            ? `${formatPct(indicators.relative_strength.excess_return_pct)} vs ${indicators.relative_strength.benchmark_symbol}`
            : '—',
        },
      ]
    : []

  return (
    <div className="space-y-4">
      <DemoDataBanner provider={providerName} />

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Chart symbol"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm font-semibold text-white"
          >
            {Array.from(new Set([symbol, ...DEFAULT_SYMBOLS])).map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <select
            aria-label="Candle interval"
            value={interval}
            onChange={(e) => setInterval(e.target.value as CandleInterval)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-200"
          >
            {INTERVALS.map((iv) => (
              <option key={iv} value={iv}>
                {iv}
              </option>
            ))}
          </select>
          <StatusBadge
            label={`${indicators?.completed_candle_count ?? 0} Completed Bars`}
            tone="neutral"
          />
          {indicators && indicators.excluded_incomplete_count > 0 ? (
            <StatusBadge
              label={`${indicators.excluded_incomplete_count} Incomplete Excluded`}
              tone="warn"
            />
          ) : null}
        </div>
        <button
          type="button"
          onClick={() => void handleSync()}
          disabled={busy}
          className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-60"
        >
          {busy ? 'Syncing...' : 'Sync Candles'}
        </button>
      </div>

      <div className="flex flex-wrap gap-3 text-xs text-slate-300">
        {[
          { label: 'EMA 9', checked: showEma9, set: setShowEma9 },
          { label: 'EMA 21', checked: showEma21, set: setShowEma21 },
          { label: 'SMA 20', checked: showSma20, set: setShowSma20 },
          { label: 'Volume', checked: showVolume, set: setShowVolume },
        ].map((item) => (
          <label key={item.label} className="inline-flex cursor-pointer items-center gap-1.5">
            <input
              type="checkbox"
              checked={item.checked}
              onChange={(e) => item.set(e.target.checked)}
              className="accent-sky-500"
            />
            {item.label}
          </label>
        ))}
      </div>

      {error ? (
        <ErrorBanner message={error} onRetry={() => void load(symbol, interval)} retrying={busy} />
      ) : null}

      <CandlestickChart
        candles={candles}
        showEma9={showEma9}
        showEma21={showEma21}
        showSma20={showSma20}
        showVolume={showVolume}
      />

      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <h2 className="text-sm font-semibold text-white">Technical Indicators Snapshot</h2>
        <p className="mt-0.5 text-xs text-slate-400">
          Computed deterministically in Decimal from completed candles only (no look-ahead bias).
        </p>
        <div className="mt-4 grid gap-3 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5">
          {metricRows.map((m) => (
            <div key={m.label} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] uppercase tracking-wide text-slate-400">{m.label}</p>
              <p className="mt-1 font-mono text-sm font-semibold text-white">{m.value}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
