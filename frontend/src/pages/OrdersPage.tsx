import { useCallback, useEffect, useState } from 'react'
import { tradingApi } from '../api/trading'
import { ErrorBanner } from '../components/ErrorBanner'
import { StatusBadge } from '../components/StatusBadge'
import type { FillView, InstrumentItem, OrderView } from '../types/trading'
import { formatInr, formatIst, formatNum } from '../utils/format'

export function OrdersPage() {
  const [orders, setOrders] = useState<OrderView[]>([])
  const [instruments, setInstruments] = useState<InstrumentItem[]>([])
  const [selectedFills, setSelectedFills] = useState<Record<string, FillView[]>>({})
  const [instrumentId, setInstrumentId] = useState('')
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY')
  const [orderType, setOrderType] = useState<'MARKET' | 'LIMIT'>('MARKET')
  const [quantity, setQuantity] = useState('1')
  const [limitPrice, setLimitPrice] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const [o, inst] = await Promise.all([tradingApi.listOrders(100), tradingApi.listInstruments('', 100)])
      setOrders(o)
      setInstruments(inst.items)
      if (!instrumentId && inst.items[0]) setInstrumentId(inst.items[0].id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load orders.')
    }
  }, [instrumentId])

  useEffect(() => {
    void load()
  }, [load])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!instrumentId) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await tradingApi.submitOrder({
        client_order_id: `ui-${Date.now()}`,
        instrument_id: instrumentId,
        side,
        order_type: orderType,
        quantity,
        ...(orderType === 'LIMIT' ? { limit_price: limitPrice } : {}),
      })
      setNotice('Simulated PAPER order submitted.')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Order submission failed.')
    } finally {
      setBusy(false)
    }
  }

  const handleCancel = async (orderId: string) => {
    setBusy(true)
    setError(null)
    try {
      await tradingApi.cancelOrder(orderId)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Cancel failed.')
    } finally {
      setBusy(false)
    }
  }

  const handleProcess = async () => {
    setBusy(true)
    setError(null)
    try {
      await tradingApi.processOrders()
      setNotice('Processed pending PAPER order queue.')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Processing failed.')
    } finally {
      setBusy(false)
    }
  }

  const toggleFills = async (orderId: string) => {
    if (selectedFills[orderId]) {
      setSelectedFills((prev) => {
        const next = { ...prev }
        delete next[orderId]
        return next
      })
      return
    }
    try {
      const fills = await tradingApi.getOrderFills(orderId)
      setSelectedFills((prev) => ({ ...prev, [orderId]: fills }))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load fills.')
    }
  }

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-white">Submit Simulated Paper Order</h2>
            <p className="text-xs text-slate-400">
              All orders go strictly to the local PAPER OMS — never routed to a real broker.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge label="Simulated Trade" tone="sim" />
            <button
              type="button"
              onClick={() => void handleProcess()}
              disabled={busy}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Process Queue
            </button>
          </div>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <select
            aria-label="Order instrument"
            value={instrumentId}
            onChange={(e) => setInstrumentId(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          >
            {instruments.map((inst) => (
              <option key={inst.id} value={inst.id}>
                {inst.symbol} ({inst.exchange})
              </option>
            ))}
          </select>
          <select
            aria-label="Order side"
            value={side}
            onChange={(e) => setSide(e.target.value as 'BUY' | 'SELL')}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          >
            <option value="BUY">BUY (Paper)</option>
            <option value="SELL">SELL (Paper)</option>
          </select>
          <select
            aria-label="Order type"
            value={orderType}
            onChange={(e) => setOrderType(e.target.value as 'MARKET' | 'LIMIT')}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          >
            <option value="MARKET">MARKET</option>
            <option value="LIMIT">LIMIT</option>
          </select>
          <input
            aria-label="Order quantity"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value)}
            placeholder="Quantity"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          />
          <input
            aria-label="Limit price"
            value={limitPrice}
            disabled={orderType !== 'LIMIT'}
            onChange={(e) => setLimitPrice(e.target.value)}
            placeholder={orderType === 'LIMIT' ? 'Limit Price (INR)' : 'Market Price'}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white disabled:opacity-40"
          />
          <button
            type="submit"
            disabled={busy || !instrumentId}
            className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-60"
          >
            Place Paper Order
          </button>
        </form>
      </section>

      {notice ? (
        <p className="rounded-lg border border-emerald-500/30 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-200">
          {notice}
        </p>
      ) : null}
      {error ? <ErrorBanner message={error} onRetry={() => void load()} retrying={busy} /> : null}

      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
        <table className="min-w-full divide-y divide-slate-800 text-sm">
          <thead className="bg-slate-900 text-left text-xs uppercase text-slate-400">
            <tr>
              <th className="px-4 py-3">Client ID</th>
              <th className="px-4 py-3">Mode</th>
              <th className="px-4 py-3">Side / Type</th>
              <th className="px-4 py-3 text-right">Qty / Filled</th>
              <th className="px-4 py-3 text-right">Limit</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Created (IST)</th>
              <th className="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {orders.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-8 text-center text-slate-400">
                  No simulated paper orders yet.
                </td>
              </tr>
            ) : (
              orders.map((order) => (
                <tr key={order.id} className="hover:bg-slate-800/30">
                  <td className="px-4 py-3 font-mono text-xs text-slate-200">
                    {order.client_order_id}
                    {selectedFills[order.id] ? (
                      <div className="mt-2 space-y-1 rounded border border-slate-800 bg-slate-950 p-2 text-[11px] text-slate-300">
                        {selectedFills[order.id]?.length === 0 ? (
                          <span>No fills recorded.</span>
                        ) : (
                          selectedFills[order.id]?.map((f) => (
                            <p key={f.id}>
                              Fill: {formatNum(f.quantity, 4)} @ {formatInr(f.price)} (fee{' '}
                              {formatInr(f.commission)}) · {formatIst(f.filled_at)}
                            </p>
                          ))
                        )}
                      </div>
                    ) : null}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge label="PAPER" tone="paper" />
                  </td>
                  <td className="px-4 py-3">
                    <span className={order.side === 'BUY' ? 'text-emerald-300' : 'text-rose-300'}>
                      {order.side}
                    </span>{' '}
                    <span className="text-xs text-slate-400">{order.order_type}</span>
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-slate-200">
                    {formatNum(order.quantity, 2)} / {formatNum(order.filled_quantity, 2)}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-slate-300">
                    {formatInr(order.limit_price)}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge
                      label={order.status}
                      tone={
                        order.status === 'FILLED'
                          ? 'ok'
                          : order.status === 'PENDING' || order.status === 'PARTIALLY_FILLED'
                            ? 'warn'
                            : 'neutral'
                      }
                    />
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-400">{formatIst(order.created_at)}</td>
                  <td className="space-x-2 px-4 py-3 text-right whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => void toggleFills(order.id)}
                      className="rounded border border-slate-700 px-2 py-1 text-xs text-sky-300 hover:bg-slate-800"
                    >
                      {selectedFills[order.id] ? 'Hide Fills' : 'Fills'}
                    </button>
                    {(order.status === 'PENDING' || order.status === 'PARTIALLY_FILLED') ? (
                      <button
                        type="button"
                        onClick={() => void handleCancel(order.id)}
                        disabled={busy}
                        className="rounded border border-rose-500/40 px-2 py-1 text-xs text-rose-300 hover:bg-rose-950/50"
                      >
                        Cancel
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
