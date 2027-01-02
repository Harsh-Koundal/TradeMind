import { useCallback, useEffect, useState } from 'react'
import { fetchPlatformSnapshot } from './api/system'
import { TradingViewPage } from './pages/TradingViewPage'
import { ErrorBanner } from './components/ErrorBanner'
import { StatusBadge, type BadgeTone } from './components/StatusBadge'
import { StatusCard } from './components/StatusCard'
import type { ComponentCheck, PlatformSnapshot } from './types/system'

function checkTone(status: ComponentCheck['status']): BadgeTone {
  if (status === 'ok') return 'ok'
  if (status === 'pending') return 'warn'
  return 'error'
}

export function App() {
  const [tradingView, setTradingView] = useState(false)
  const [snapshot, setSnapshot] = useState<PlatformSnapshot | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState<boolean>(true)
  const [refreshing, setRefreshing] = useState<boolean>(false)

  const handleRefresh = useCallback(async () => {
    setRefreshing(true)
    setError(null)
    try {
      const data = await fetchPlatformSnapshot()
      setSnapshot(data)
    } catch (err) {
      setSnapshot(null)
      setError(err instanceof Error ? err.message : 'Unable to reach TradeMind backend.')
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    fetchPlatformSnapshot(controller.signal)
      .then((data) => {
        setSnapshot(data)
        setError(null)
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') {
          return
        }
        setSnapshot(null)
        setError(err instanceof Error ? err.message : 'Unable to reach TradeMind backend.')
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      })
    return () => controller.abort()
  }, [])

  const readinessTone: BadgeTone = snapshot
    ? snapshot.readiness.status === 'ready'
      ? 'ok'
      : 'warn'
    : 'neutral'

  const capabilityRows = snapshot
    ? [
        { label: 'Paper mode only', enabled: snapshot.systemInfo.capabilities.paper_mode_only },
        { label: 'Localhost-only default', enabled: snapshot.systemInfo.capabilities.localhost_only_default },
        { label: 'Read-only market data', enabled: snapshot.systemInfo.capabilities.market_data },
        { label: 'Research strategies (no orders)', enabled: snapshot.systemInfo.capabilities.strategies },
        { label: 'AI research engine', enabled: snapshot.systemInfo.capabilities.ai_research },
        { label: 'Automated PAPER engine', enabled: snapshot.systemInfo.capabilities.automation },
        { label: 'Broker order execution', enabled: snapshot.systemInfo.capabilities.broker_execution },
        { label: 'Live real-money trading', enabled: snapshot.systemInfo.capabilities.live_trading },
      ]
    : []

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <div className="mx-auto max-w-5xl px-4 py-10 sm:px-6 lg:px-8">
        <header className="flex flex-col gap-4 border-b border-slate-800 pb-6 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-2xl font-bold tracking-tight text-white">TradeMind AI</h1>
              <StatusBadge label="Paper Mode Only" tone="paper" />
              {snapshot && <StatusBadge label={snapshot.systemInfo.phase.replace(/ — .*/, '')} tone="neutral" />}
            </div>
            <p className="mt-2 text-sm text-slate-400">
              Locally hosted, single-user algorithmic stock research and paper trading platform
              foundation. No live trading or broker execution is enabled.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void handleRefresh()}
            disabled={loading || refreshing}
            className="shrink-0 self-start rounded-lg border border-slate-700 bg-slate-900 px-4 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400 disabled:cursor-not-allowed disabled:opacity-60 sm:self-center"
          >
            {refreshing ? 'Refreshing...' : 'Refresh Status'}
          </button>
        </header>

        <nav aria-label="Workspace" className="mt-5 flex flex-wrap gap-2 text-sm">
          {['System status', 'TradingView Paper Trading'].map((label, i) => (
            <button key={label} aria-pressed={tradingView === (i === 1)}
              className="rounded-lg border border-slate-700 px-4 py-2 aria-pressed:border-sky-400 aria-pressed:bg-sky-950 aria-pressed:text-sky-200"
              onClick={() => setTradingView(i === 1)}>{label}</button>
          ))}
        </nav>
        <main className="mt-8 space-y-6">
          {tradingView ? <TradingViewPage /> : <>
          {loading && !snapshot ? (
            <div
              role="status"
              aria-live="polite"
              className="rounded-xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-400"
            >
              Checking backend health, database readiness, and system configuration...
            </div>
          ) : null}

          {error ? (
            <ErrorBanner
              message={error}
              onRetry={() => void handleRefresh()}
              retrying={refreshing}
            />
          ) : null}

          {snapshot ? (
            <>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <StatusCard
                  title="API Liveness"
                  value={`v${snapshot.health.version}`}
                  detail={`Environment: ${snapshot.health.environment}`}
                  badgeLabel={snapshot.health.status}
                  badgeTone="ok"
                />
                <StatusCard
                  title="System Readiness"
                  value={snapshot.readiness.status === 'ready' ? 'Ready' : 'Not Ready'}
                  detail={`HTTP ${snapshot.readinessStatusCode} from /ready`}
                  badgeLabel={snapshot.readiness.status === 'ready' ? 'ok' : 'degraded'}
                  badgeTone={readinessTone}
                />
                <StatusCard
                  title="Execution Safety"
                  value={snapshot.systemInfo.execution_mode}
                  detail={`Base currency: ${snapshot.systemInfo.default_base_currency} · Localhost only: ${snapshot.systemInfo.localhost_only ? 'Yes' : 'Container override'}`}
                  badgeLabel="PAPER"
                  badgeTone="paper"
                />
              </div>

              <div className="grid gap-6 lg:grid-cols-2">
                <section
                  aria-labelledby="dependency-checks-heading"
                  className="rounded-xl border border-slate-800 bg-slate-900/70 p-6"
                >
                  <h2 id="dependency-checks-heading" className="text-base font-semibold text-white">
                    Readiness Checks
                  </h2>
                  <p className="mt-1 text-sm text-slate-400">
                    PostgreSQL connectivity and Alembic migration state.
                  </p>
                  <ul className="mt-4 divide-y divide-slate-800">
                    {Object.entries(snapshot.readiness.checks).map(([name, check]) => (
                      <li key={name} className="flex items-start justify-between gap-4 py-3">
                        <div>
                          <p className="text-sm font-medium capitalize text-slate-200">{name}</p>
                          <p className="mt-0.5 text-xs text-slate-400">{check.detail}</p>
                        </div>
                        <StatusBadge label={check.status} tone={checkTone(check.status)} />
                      </li>
                    ))}
                  </ul>
                </section>

                <section
                  aria-labelledby="capabilities-heading"
                  className="rounded-xl border border-slate-800 bg-slate-900/70 p-6"
                >
                  <h2 id="capabilities-heading" className="text-base font-semibold text-white">
                    Platform Capabilities
                  </h2>
                  <p className="mt-1 text-sm text-slate-400">
                    {snapshot.systemInfo.phase}
                  </p>
                  <ul className="mt-4 divide-y divide-slate-800">
                    {capabilityRows.map((row) => (
                      <li key={row.label} className="flex items-center justify-between gap-4 py-3">
                        <span className="text-sm text-slate-200">{row.label}</span>
                        <StatusBadge
                          label={row.enabled ? 'Enabled' : 'Disabled'}
                          tone={row.enabled ? 'ok' : 'neutral'}
                        />
                      </li>
                    ))}
                  </ul>
                </section>
              </div>

              <footer className="border-t border-slate-800 pt-4 text-xs text-slate-500">
                Last checked: {new Date(snapshot.readiness.timestamp).toLocaleString()} · Supported
                execution modes: {snapshot.systemInfo.supported_execution_modes.join(', ')}
              </footer>
            </>
          ) : null}
          </>}
        </main>
      </div>
    </div>
  )
}

export default App
