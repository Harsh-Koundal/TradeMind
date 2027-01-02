import { useCallback, useEffect, useState } from 'react'
import { tradingApi } from '../api/trading'
import { ErrorBanner } from '../components/ErrorBanner'
import { StatusBadge } from '../components/StatusBadge'
import type { AIDecision, SignalCandidate, StrategyMetadata } from '../types/trading'
import { formatIst } from '../utils/format'

export function AiResearchPage() {
  const [strategies, setStrategies] = useState<StrategyMetadata[]>([])
  const [signals, setSignals] = useState<SignalCandidate[]>([])
  const [symbol, setSymbol] = useState('RELIANCE')
  const [strategyId, setStrategyId] = useState('trend_following_ema_macd')
  const [quantity, setQuantity] = useState('1')
  const [latestDecision, setLatestDecision] = useState<AIDecision | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const [strats, sigs] = await Promise.all([
        tradingApi.listStrategies(),
        tradingApi.listSignals(50),
      ])
      setStrategies(strats)
      setSignals(sigs)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load research history.')
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const handleEvaluateAi = async () => {
    setBusy(true)
    setError(null)
    try {
      const decision = await tradingApi.evaluateAiResearch(symbol.toUpperCase(), strategyId, quantity)
      setLatestDecision(decision)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'AI research evaluation failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-white">Advisory AI Research Evaluation</h2>
            <p className="text-xs text-slate-400">
              AI assessments are strictly advisory and never submit orders directly.
            </p>
          </div>
          <StatusBadge label="Advisory Only · No Execution" tone="sim" />
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-4">
          <input
            aria-label="Research symbol"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value.toUpperCase())}
            placeholder="RELIANCE"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          />
          <select
            aria-label="Research strategy"
            value={strategyId}
            onChange={(e) => setStrategyId(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          >
            {(strategies.length > 0
              ? strategies
              : [{ strategy_id: 'trend_following_ema_macd', name: 'Trend-Following Baseline' }]
            ).map((s) => (
              <option key={s.strategy_id} value={s.strategy_id}>
                {s.name}
              </option>
            ))}
          </select>
          <input
            aria-label="Proposed quantity"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            placeholder="1"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          />
          <button
            type="button"
            onClick={() => void handleEvaluateAi()}
            disabled={busy}
            className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-60"
          >
            {busy ? 'Evaluating...' : 'Evaluate Agreement'}
          </button>
        </div>

        {error ? <div className="mt-4"><ErrorBanner message={error} onRetry={() => void load()} retrying={busy} /></div> : null}

        {latestDecision ? (
          <div className="mt-5 rounded-xl border border-slate-700 bg-slate-950/70 p-4 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge
                label={`Decision: ${latestDecision.action}`}
                tone={
                  latestDecision.action === 'BUY'
                    ? 'ok'
                    : latestDecision.action === 'SELL'
                      ? 'error'
                      : 'neutral'
                }
              />
              <StatusBadge label={`Risk: ${latestDecision.risk_status}`} tone={latestDecision.risk_status === 'PASSED' ? 'ok' : 'warn'} />
              <StatusBadge label={`Reason: ${latestDecision.reason}`} tone="neutral" />
              <span className="text-xs text-slate-400">
                Provider: {latestDecision.provider} · {latestDecision.model || 'default'}
              </span>
            </div>
            {latestDecision.assessment ? (
              <div className="mt-3 space-y-1 text-xs text-slate-300">
                <p>
                  Uncertainty:{' '}
                  <strong className="font-mono">
                    {(latestDecision.assessment.uncertainty * 100).toFixed(1)}%
                  </strong>{' '}
                  · Evidence cited: {latestDecision.assessment.evidence_ids.join(', ')}
                </p>
                <ul className="list-disc pl-5 text-slate-400">
                  {latestDecision.assessment.reasons.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        ) : null}
      </section>

      <section className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
        <div className="border-b border-slate-800 px-5 py-3">
          <h2 className="text-sm font-semibold text-white">Signal &amp; Decision History</h2>
        </div>
        <table className="min-w-full divide-y divide-slate-800 text-sm">
          <thead className="bg-slate-900 text-left text-xs uppercase text-slate-400">
            <tr>
              <th className="px-4 py-3">Symbol</th>
              <th className="px-4 py-3">Strategy</th>
              <th className="px-4 py-3">Action</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3 text-right">Confidence</th>
              <th className="px-4 py-3">Summary</th>
              <th className="px-4 py-3">As Of (IST)</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {signals.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-400">
                  No signal candidates persisted yet.
                </td>
              </tr>
            ) : (
              signals.map((sig, i) => (
                <tr key={sig.id ?? i} className="hover:bg-slate-800/30">
                  <td className="px-4 py-3 font-semibold text-white">{sig.symbol}</td>
                  <td className="px-4 py-3 text-xs text-slate-300">
                    {sig.strategy_id}
                    <span className="block font-mono text-[10px] text-slate-500">
                      v{sig.strategy_version} · {sig.config_hash}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge
                      label={sig.action}
                      tone={sig.action === 'BUY' ? 'ok' : sig.action === 'SELL' ? 'error' : 'neutral'}
                    />
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge
                      label={sig.status}
                      tone={sig.status === 'ACTIVE' ? 'ok' : 'warn'}
                    />
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-slate-200">
                    {(Number(sig.confidence) * 100).toFixed(0)}%
                  </td>
                  <td className="max-w-xs px-4 py-3 text-xs text-slate-400">{sig.summary}</td>
                  <td className="px-4 py-3 text-xs text-slate-400">{formatIst(sig.as_of_utc)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </div>
  )
}
