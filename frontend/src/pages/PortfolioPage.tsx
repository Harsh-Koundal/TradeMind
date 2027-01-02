import { useCallback, useEffect, useState } from 'react'
import { tradingApi } from '../api/trading'
import { ErrorBanner } from '../components/ErrorBanner'
import { StatusBadge } from '../components/StatusBadge'
import type { LedgerEntry, Portfolio } from '../types/trading'
import { formatInr, formatIst, formatNum, pnlClass } from '../utils/format'

interface PortfolioPageProps {
  livePortfolio: Portfolio | null
}

export function PortfolioPage({ livePortfolio }: PortfolioPageProps) {
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null)
  const [ledger, setLedger] = useState<LedgerEntry[]>([])
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    return Promise.all([tradingApi.getPortfolio(), tradingApi.getLedger(50)]).then(([p, l]) => {
      setError(null)
      setPortfolio(p)
      setLedger(l)
    }).catch((err: unknown) => {
      setError(err instanceof Error ? err.message : 'Failed to load paper portfolio.')
    })
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const view = livePortfolio ?? portfolio

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-sky-500/30 bg-sky-950/20 px-4 py-3">
        <span className="text-sm font-medium text-sky-100">
          Simulated Paper Portfolio (Virtual INR — not linked to any real brokerage balance)
        </span>
        <StatusBadge label="Simulated Trade Ledger" tone="sim" />
      </div>

      {error ? <ErrorBanner message={error} onRetry={() => void load()} retrying={false} /> : null}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {[
          { label: 'Starting Capital', val: view?.starting_capital },
          { label: 'Total Equity', val: view?.equity },
          { label: 'Available Cash', val: view?.available_cash },
          { label: 'Reserved Cash', val: view?.reserved_cash },
          { label: 'Realized P&L', val: view?.realized_pnl, colored: true },
        ].map((card) => (
          <div key={card.label} className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <p className="text-xs uppercase tracking-wide text-slate-400">{card.label}</p>
            <p
              className={`mt-1.5 font-mono text-lg font-semibold ${
                card.colored ? pnlClass(card.val) : 'text-white'
              }`}
            >
              {formatInr(card.val)}
            </p>
          </div>
        ))}
      </div>

      <section className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
        <div className="border-b border-slate-800 px-5 py-3">
          <h2 className="text-sm font-semibold text-white">Open Simulated Holdings</h2>
        </div>
        <table className="min-w-full divide-y divide-slate-800 text-sm">
          <thead className="bg-slate-900 text-left text-xs uppercase text-slate-400">
            <tr>
              <th className="px-4 py-3">Symbol</th>
              <th className="px-4 py-3 text-right">Qty</th>
              <th className="px-4 py-3 text-right">Reserved</th>
              <th className="px-4 py-3 text-right">Avg Cost</th>
              <th className="px-4 py-3 text-right">Mark Price</th>
              <th className="px-4 py-3 text-right">Market Value</th>
              <th className="px-4 py-3 text-right">Unrealized P&amp;L</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {!view || view.positions.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-400">
                  No open paper positions.
                </td>
              </tr>
            ) : (
              view.positions.map((pos) => (
                <tr key={pos.instrument_id} className="hover:bg-slate-800/30">
                  <td className="px-4 py-3 font-semibold text-white">{pos.symbol}</td>
                  <td className="px-4 py-3 text-right font-mono text-slate-200">{formatNum(pos.quantity, 4)}</td>
                  <td className="px-4 py-3 text-right font-mono text-slate-400">{formatNum(pos.reserved_shares, 4)}</td>
                  <td className="px-4 py-3 text-right font-mono text-slate-200">{formatInr(pos.average_cost)}</td>
                  <td className="px-4 py-3 text-right font-mono text-slate-200">{formatInr(pos.quote_price)}</td>
                  <td className="px-4 py-3 text-right font-mono text-white">{formatInr(pos.market_value)}</td>
                  <td className={`px-4 py-3 text-right font-mono ${pnlClass(pos.unrealized_pnl)}`}>
                    {formatInr(pos.unrealized_pnl)}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      <section className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
        <div className="border-b border-slate-800 px-5 py-3">
          <h2 className="text-sm font-semibold text-white">Append-Only Paper Ledger</h2>
        </div>
        <table className="min-w-full divide-y divide-slate-800 text-xs">
          <thead className="bg-slate-900 text-left uppercase text-slate-400">
            <tr>
              <th className="px-4 py-2.5">Seq</th>
              <th className="px-4 py-2.5">Kind</th>
              <th className="px-4 py-2.5 text-right">Cash Delta</th>
              <th className="px-4 py-2.5 text-right">Shares Delta</th>
              <th className="px-4 py-2.5 text-right">Fee + Tax</th>
              <th className="px-4 py-2.5 text-right">Realized Delta</th>
              <th className="px-4 py-2.5">Time (IST)</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800 font-mono">
            {ledger.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-6 text-center font-sans text-slate-400">
                  No journal entries yet.
                </td>
              </tr>
            ) : (
              ledger.map((e) => (
                <tr key={e.sequence}>
                  <td className="px-4 py-2 text-slate-400">#{e.sequence}</td>
                  <td className="px-4 py-2 font-sans text-slate-200">{e.kind}</td>
                  <td className={`px-4 py-2 text-right ${pnlClass(e.cash_delta)}`}>{formatInr(e.cash_delta)}</td>
                  <td className="px-4 py-2 text-right text-slate-300">{formatNum(e.shares_delta, 4)}</td>
                  <td className="px-4 py-2 text-right text-slate-400">
                    {formatInr(Number(e.fee) + Number(e.tax))}
                  </td>
                  <td className={`px-4 py-2 text-right ${pnlClass(e.realized_delta)}`}>
                    {formatInr(e.realized_delta)}
                  </td>
                  <td className="px-4 py-2 font-sans text-slate-400">{formatIst(e.created_at)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </div>
  )
}
