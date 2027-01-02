import { RefreshCw, Search } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { tradingApi } from '../api/trading'
import { DemoDataBanner } from '../components/DemoDataBanner'
import { ErrorBanner } from '../components/ErrorBanner'
import { StatusBadge } from '../components/StatusBadge'
import type { InstrumentItem, QuoteItem } from '../types/trading'
import { formatInr, formatIst, formatPct, pnlClass } from '../utils/format'

interface WatchlistPageProps {
  liveQuotes: QuoteItem[]
  providerName: string
  onOpenChart: (symbol: string) => void
}

export function WatchlistPage({ liveQuotes, providerName, onOpenChart }: WatchlistPageProps) {
  const [instruments, setInstruments] = useState<InstrumentItem[]>([])
  const [quotes, setQuotes] = useState<QuoteItem[]>([])
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const latestRequest = useRef(0)
  const load = useCallback((search = '') => {
    const request = ++latestRequest.current
    return Promise.all([
      tradingApi.listInstruments(search, 100),
      tradingApi.getQuotes(),
    ]).then(([instRes, qRes]) => {
      if (request !== latestRequest.current) return
      setError(null)
      setInstruments(instRes.items)
      setQuotes(qRes)
    }).catch((err: unknown) => {
      if (request !== latestRequest.current) return
      setError(err instanceof Error ? err.message : 'Failed to load watchlist.')
    }).finally(() => {
      if (request === latestRequest.current) setLoading(false)
    })
  }, [])

  useEffect(() => {
    void load('')
  }, [load])

  const effectiveQuotes = liveQuotes.length > 0 ? liveQuotes : quotes
  const quoteBySymbol = new Map(effectiveQuotes.map((q) => [q.symbol, q]))

  const handleSyncInstruments = async () => {
    setBusy(true)
    setNotice(null)
    setError(null)
    try {
      await tradingApi.syncInstruments('NSE')
      setNotice('Instruments synchronized from active read-only provider.')
      await load(query)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Instrument sync failed.')
    } finally {
      setBusy(false)
    }
  }

  const handleRefreshQuotes = async () => {
    const syms = instruments.map((i) => i.symbol).slice(0, 50)
    if (syms.length === 0) return
    setBusy(true)
    setNotice(null)
    setError(null)
    try {
      const res = await tradingApi.refreshQuotes(syms)
      setNotice(`Refreshed ${res.stored_count} quotes.`)
      await load(query)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Quote refresh failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <DemoDataBanner provider={providerName} />

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative flex-1 max-w-md">
          <Search
            className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
            aria-hidden="true"
          />
          <input
            type="search"
            aria-label="Search watchlist symbols"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              void load(e.target.value)
            }}
            placeholder="Search symbol or company..."
            className="w-full rounded-lg border border-slate-700 bg-slate-900 py-2 pl-9 pr-3 text-sm text-white placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
          />
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void handleSyncInstruments()}
            disabled={busy}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 transition hover:bg-slate-800 disabled:opacity-60"
          >
            Sync Instruments
          </button>
          <button
            type="button"
            onClick={() => void handleRefreshQuotes()}
            disabled={busy || instruments.length === 0}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${busy ? 'animate-spin' : ''}`} aria-hidden="true" />
            Refresh Quotes
          </button>
        </div>
      </div>

      {notice ? (
        <p className="rounded-lg border border-emerald-500/30 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-200">
          {notice}
        </p>
      ) : null}
      {error ? <ErrorBanner message={error} onRetry={() => void load(query)} retrying={loading} /> : null}

      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
        <table className="min-w-full divide-y divide-slate-800 text-sm">
          <thead className="bg-slate-900 text-left text-xs uppercase tracking-wide text-slate-400">
            <tr>
              <th className="px-4 py-3">Symbol</th>
              <th className="px-4 py-3">Token</th>
              <th className="px-4 py-3 text-right">LTP</th>
              <th className="px-4 py-3 text-right">Change %</th>
              <th className="px-4 py-3 text-right">Volume</th>
              <th className="px-4 py-3">Freshness</th>
              <th className="px-4 py-3">Source</th>
              <th className="px-4 py-3 text-right">Chart</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {loading ? (
              <tr>
                <td colSpan={8} className="px-4 py-8 text-center text-slate-400">
                  Loading instruments and quotes...
                </td>
              </tr>
            ) : instruments.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-8 text-center text-slate-400">
                  No instruments synced yet. Click “Sync Instruments” to populate the watchlist.
                </td>
              </tr>
            ) : (
              instruments.map((inst) => {
                const q = quoteBySymbol.get(inst.symbol)
                return (
                  <tr key={inst.id} className="hover:bg-slate-800/40">
                    <td className="px-4 py-3">
                      <p className="font-semibold text-white">{inst.symbol}</p>
                      <p className="text-xs text-slate-400">{inst.name}</p>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-300">
                      {inst.active_mapping?.provider_token ?? '—'}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-white">
                      {q ? formatInr(q.ltp) : '—'}
                    </td>
                    <td className={`px-4 py-3 text-right font-mono ${pnlClass(q?.percent_change)}`}>
                      {q ? formatPct(q.percent_change) : '—'}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-slate-300">
                      {q?.volume != null ? q.volume.toLocaleString('en-IN') : '—'}
                    </td>
                    <td className="px-4 py-3">
                      {q ? (
                        <div>
                          <StatusBadge
                            label={q.is_stale ? 'Stale' : 'Fresh'}
                            tone={q.is_stale ? 'warn' : 'ok'}
                          />
                          <p className="mt-1 text-[10px] text-slate-500">
                            {formatIst(q.source_timestamp ?? q.fetched_at)}
                          </p>
                        </div>
                      ) : (
                        <StatusBadge label="No Quote" tone="neutral" />
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge
                        label={(q?.provider ?? providerName) === 'fixture' ? 'Demo' : 'Live Feed'}
                        tone={(q?.provider ?? providerName) === 'fixture' ? 'demo' : 'ok'}
                      />
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => onOpenChart(inst.symbol)}
                        className="rounded-md border border-slate-700 px-2.5 py-1 text-xs font-medium text-sky-300 hover:bg-slate-800"
                      >
                        Open
                      </button>
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
