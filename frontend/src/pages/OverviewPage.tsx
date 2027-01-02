import { Activity, AlertOctagon, ArrowRight, Bot, ShieldCheck } from 'lucide-react'
import { StatusBadge } from '../components/StatusBadge'
import type {
  AutomationStatusView,
  MonitoringAlertView,
  Portfolio,
  SignalCandidate,
} from '../types/trading'
import { formatInr, formatIst, pnlClass } from '../utils/format'

interface OverviewPageProps {
  portfolio: Portfolio | null
  automation: AutomationStatusView | null
  signals: SignalCandidate[]
  alerts: MonitoringAlertView[]
  activeOrdersCount: number
  providerName: string
  onNavigate: (tab: string) => void
}

export function OverviewPage({
  portfolio,
  automation,
  signals,
  alerts,
  activeOrdersCount,
  providerName,
  onNavigate,
}: OverviewPageProps) {
  const controlState = automation?.control.state ?? 'RUNNING'
  const controlTone =
    controlState === 'RUNNING' ? 'ok' : controlState === 'PAUSED' ? 'warn' : 'error'
  const unackAlerts = alerts.filter((a) => !a.acknowledged)

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wide text-slate-400">
              Simulated Equity
            </span>
            <StatusBadge label="PAPER" tone="paper" />
          </div>
          <p className="mt-2 font-mono text-2xl font-semibold text-white">
            {portfolio ? formatInr(portfolio.equity) : '—'}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Cash: {portfolio ? formatInr(portfolio.available_cash) : '—'} · Reserved:{' '}
            {portfolio ? formatInr(portfolio.reserved_cash) : '—'}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wide text-slate-400">
              Simulated P&amp;L
            </span>
            <StatusBadge label="No Real Funds" tone="sim" />
          </div>
          <p className={`mt-2 font-mono text-2xl font-semibold ${pnlClass(portfolio?.realized_pnl)}`}>
            {portfolio ? formatInr(portfolio.realized_pnl) : '—'}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Realized · Unrealized:{' '}
            <span className={pnlClass(portfolio?.unrealized_pnl)}>
              {portfolio ? formatInr(portfolio.unrealized_pnl) : '—'}
            </span>
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wide text-slate-400">
              Engine State
            </span>
            <StatusBadge label={controlState} tone={controlTone} />
          </div>
          <p className="mt-2 text-2xl font-semibold text-white">
            {automation?.nse_session.is_market_open ? 'NSE Open' : 'NSE Closed'}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            {automation?.nse_session.holiday_name
              ? `Holiday: ${automation.nse_session.holiday_name}`
              : `Last session: ${automation?.nse_session.last_trading_day ?? '—'}`}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wide text-slate-400">
              Orders &amp; Alerts
            </span>
            <StatusBadge
              label={unackAlerts.length > 0 ? `${unackAlerts.length} Alerts` : 'Healthy'}
              tone={unackAlerts.length > 0 ? 'warn' : 'ok'}
            />
          </div>
          <p className="mt-2 font-mono text-2xl font-semibold text-white">{activeOrdersCount}</p>
          <p className="mt-1 text-xs text-slate-400">
            Active pending PAPER orders · {portfolio?.positions.length ?? 0} open positions
          </p>
        </div>
      </div>

      {/* Clear separation banner: Simulated vs Real */}
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="rounded-xl border border-sky-500/30 bg-sky-950/20 p-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-sky-200">
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            Simulated Paper Trading Only
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
            All positions, orders, fills, and P&amp;L are simulated in PostgreSQL. Broker access is
            strictly read-only; live order execution is disabled.
          </p>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Activity className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            Market Data Source
          </div>
          <p className="mt-1.5 text-xs text-slate-300">
            Active provider:{' '}
            <code className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-slate-100">
              {providerName}
            </code>{' '}
            {providerName === 'fixture' ? '(Demonstration synthetic data)' : '(Authorized read-only)'}
          </p>
        </div>
        <button
          type="button"
          onClick={() => onNavigate('emergency')}
          className="flex flex-col items-start rounded-xl border border-rose-500/30 bg-rose-950/20 p-4 text-left transition hover:border-rose-400/60 hover:bg-rose-950/35 focus-visible:outline-2 focus-visible:outline-rose-400"
        >
          <span className="flex items-center gap-2 text-sm font-semibold text-rose-200">
            <AlertOctagon className="h-4 w-4" aria-hidden="true" />
            Emergency Pause &amp; Kill Switch
          </span>
          <span className="mt-1.5 flex items-center gap-1 text-xs text-rose-200/80">
            Open controls <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </span>
        </button>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
              <Bot className="h-4 w-4 text-sky-400" aria-hidden="true" />
              Recent Strategy Signals (Research Only)
            </h2>
            <button
              type="button"
              onClick={() => onNavigate('ai-research')}
              className="text-xs font-medium text-sky-400 hover:text-sky-300"
            >
              View all
            </button>
          </div>
          {signals.length === 0 ? (
            <p className="mt-4 text-sm text-slate-400">
              No strategy signals recorded yet. Sync candles and run a strategy cycle.
            </p>
          ) : (
            <ul className="mt-3 divide-y divide-slate-800">
              {signals.slice(0, 5).map((sig, idx) => (
                <li
                  key={sig.id ?? `${sig.symbol}-${idx}`}
                  className="flex items-center justify-between gap-3 py-2.5 text-sm"
                >
                  <div className="min-w-0">
                    <p className="font-medium text-white">
                      {sig.symbol}{' '}
                      <span className="text-xs font-normal text-slate-400">
                        · {sig.strategy_id} v{sig.strategy_version}
                      </span>
                    </p>
                    <p className="truncate text-xs text-slate-400">{sig.summary}</p>
                  </div>
                  <StatusBadge
                    label={sig.action}
                    tone={
                      sig.action === 'BUY' ? 'ok' : sig.action === 'SELL' ? 'error' : 'neutral'
                    }
                  />
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">Worker Jobs &amp; Monitoring</h2>
            <button
              type="button"
              onClick={() => onNavigate('workers')}
              className="text-xs font-medium text-sky-400 hover:text-sky-300"
            >
              Health details
            </button>
          </div>
          <div className="mt-3 flex flex-wrap gap-2 text-xs">
            <StatusBadge
              label={automation?.redis.connected ? 'Redis Online' : 'Redis Offline'}
              tone={automation?.redis.connected ? 'ok' : 'warn'}
            />
            <StatusBadge
              label={`${automation?.workers.filter((w) => w.status === 'ONLINE').length ?? 0} Workers Online`}
              tone="neutral"
            />
          </div>
          {(automation?.recent_jobs.length ?? 0) === 0 ? (
            <p className="mt-4 text-sm text-slate-400">No background jobs executed yet.</p>
          ) : (
            <ul className="mt-3 divide-y divide-slate-800 text-xs">
              {automation?.recent_jobs.slice(0, 5).map((job) => (
                <li key={job.id} className="flex items-center justify-between gap-3 py-2">
                  <div>
                    <p className="font-medium text-slate-200">{job.job_type}</p>
                    <p className="text-slate-400">{formatIst(job.scheduled_for)}</p>
                  </div>
                  <StatusBadge
                    label={job.status}
                    tone={
                      job.status === 'SUCCEEDED'
                        ? 'ok'
                        : job.status === 'FAILED'
                          ? 'error'
                          : job.status === 'SKIPPED'
                            ? 'neutral'
                            : 'warn'
                    }
                  />
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  )
}
