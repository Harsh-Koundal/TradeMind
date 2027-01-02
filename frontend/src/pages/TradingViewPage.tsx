import { useEffect, useRef, useState, type FormEvent } from 'react'
import { handoff, type Action, type Kind, type Outcome, type Preview, type Ticket } from '../api/handoff'
import { tradingApi } from '../api/trading'
import { StatusBadge } from '../components/StatusBadge'

const panel = 'rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4'
const input = 'mt-1 block w-full min-w-0 rounded-lg border border-slate-600 bg-slate-950 p-2 text-white focus:outline-sky-400'
const button = 'rounded-lg bg-sky-300 px-4 py-2 font-semibold text-slate-950 disabled:opacity-40 hover:bg-sky-200'
const secondary = 'rounded-lg border border-slate-600 px-4 py-2 hover:bg-slate-800 disabled:opacity-40'
const title = 'text-base font-semibold text-white'
const outcomes: Outcome[] = ['unknown', 'pending', 'working', 'filled', 'rejected', 'cancelled', 'not_sent']
const pricePattern = '(0|[1-9][0-9]{0,13})([.][0-9]{1,4})?'

function Field({ name, label, integer, optional, initial }: {
  name: string; label: string; integer?: boolean; optional?: boolean; initial?: string
}) {
  return <label>{label}
    <input className={input} name={name} required={!optional} defaultValue={initial}
      inputMode={integer ? 'numeric' : 'decimal'} maxLength={19}
      pattern={integer ? '[0-9]+' : pricePattern} />
  </label>
}

function TicketForm({ account, busy, onPreview }: {
  account: string; busy: boolean; onPreview: (ticket: Ticket) => void
}) {
  const [action, setAction] = useState<Action>('place')
  const [side, setSide] = useState<Ticket['side']>('BUY')
  const [kind, setKind] = useState<Kind>('limit')
  const [symbol, setSymbol] = useState('')
  const [quoteBusy, setQuoteBusy] = useState(false)
  const [quoteStatus, setQuoteStatus] = useState('')
  async function refresh(catalog: boolean) {
    setQuoteBusy(true)
    setQuoteStatus('')
    try {
      if (catalog) {
        await tradingApi.syncInstruments('NSE')
        setQuoteStatus('Catalog request completed. Refresh the quote for your symbol.')
      } else {
        const ticker = symbol.trim().toUpperCase().slice(4)
        const result = await tradingApi.refreshQuotes([ticker])
        const quote = result.quotes.find(q => q.symbol === ticker && q.exchange === 'NSE')
        if (!quote) throw new Error('No quote returned. Sync the independent catalog and check the symbol.')
        setQuoteStatus([quote.provider, quote.symbol, '₹' + quote.ltp,
          quote.is_stale ? 'Stale' : quote.source_timestamp ?? 'Time unknown'].join(' · '))
      }
    } catch (e) { setQuoteStatus(message(e)) }
    finally { setQuoteBusy(false) }
  }
  const existing = action === 'modify' || action === 'cancel'
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const value = (key: string) => String(data.get(key) ?? '').trim()
    onPreview({
      account, action, side, kind, symbol: value('symbol').toUpperCase(),
      order_id: value('order_id') || null, quantity: Number(value('quantity')),
      price: value('price') || null, stop_loss: value('stop_loss') || null,
      take_profit: value('take_profit') || null, cash: value('cash'),
      shares: Number(value('shares')), loss_used: value('loss_used'),
      other_positions: Number(value('other_positions')), other_exposure: value('other_exposure'),
    })
  }
  return <form className={panel} autoComplete="off" onSubmit={submit}>
    <h2 className={title}>Paper ticket · NSE equities</h2>
    <fieldset disabled={busy || quoteBusy} className="grid min-w-0 gap-4 sm:grid-cols-2">
      <label>Action
        <select className={input} value={action} onChange={e => {
          const next = e.target.value as Action
          setAction(next)
          if (next === 'close') setSide('SELL')
          setKind(next === 'close' ? 'market' : 'limit')
        }}>
          <option value="place">New order</option><option value="modify">Modify order</option>
          <option value="cancel">Cancel order</option><option value="close">Close long position</option>
        </select>
      </label>
      <label>Symbol<input className={input} name="symbol" value={symbol} onChange={e => { setSymbol(e.target.value); setQuoteStatus('') }} placeholder="NSE:RELIANCE" required maxLength={35} /></label>
      <div className="space-y-2 sm:col-span-2">
        <p>Independent data · Sync the NSE catalog once, then refresh a quote before review.
          Fixture prices allow rehearsal only.</p>
        <div className="flex flex-wrap gap-2">
          <button className={secondary} type="button" onClick={() => void refresh(true)}>Sync NSE catalog</button>
          <button className={secondary} type="button" disabled={!/^NSE:[A-Z0-9][A-Z0-9&._-]{0,30}$/i.test(symbol)}
            onClick={() => void refresh(false)}>Refresh quote</button>
        </div>
        <p role="status">{quoteBusy ? 'Requesting independent data…' : quoteStatus}</p>
      </div>
      {existing && <Field name="order_id" label="Target order ID" integer />}
      <label>Side<select className={input} value={side} disabled={action === 'close'}
        onChange={e => setSide(e.target.value as Ticket['side'])}>
        <option>BUY</option><option>SELL</option>
      </select></label>
      <Field name="quantity" label="Quantity" integer />
      <label>Order type<select className={input} value={kind} disabled={action === 'close'}
        onChange={e => setKind(e.target.value as Kind)}>
        {action !== 'modify' && <option value="market">Market</option>}
        <option value="limit">Limit</option><option value="stop">Stop</option>
      </select></label>
      {kind !== 'market' && <Field name="price" label={kind === 'limit' ? 'Limit price' : 'Stop price'} />}
      {side === 'BUY' && <>
        <Field name="stop_loss" label="Stop-loss (optional)" optional />
        <Field name="take_profit" label="Take-profit (optional)" optional />
      </>}
      {existing && <p className="sm:col-span-2">One parent order only. Verify its current terms in your client.
        For modification enter the complete desired ticket. Blank brackets require no existing bracket.</p>}
      <div className="space-y-1 border-t border-slate-700 pt-4 sm:col-span-2">
        <h3 className={title}>Independent portfolio plan · INR</h3>
        <p>Use your own planning limits, excluding the target order. Never import MCP output.
          Long only, no leverage. Check actual balances privately in your client.</p>
      </div>
      <Field name="cash" label="Available budget" />
      <Field name="shares" label="Planned available shares" integer />
      <Field name="other_exposure" label="Other exposure" />
      <Field name="other_positions" label="Other positions" integer />
      <Field name="loss_used" label="Loss budget already used" />
      <button className={button + ' self-end'} disabled={!account}>Review risk</button>
    </fieldset>
  </form>
}

function Confirmation({ preview, busy, error, approve, dismiss }: {
  preview: Preview; busy: boolean; error: string; approve: () => void; dismiss: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const [checked, setChecked] = useState(false)
  const [expired, setExpired] = useState(false)
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    dialog.showModal()
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, Date.parse(preview.expires) - Date.now()))
    return () => { clearTimeout(timer); dialog.close() }
  }, [preview])
  const r = preview.review
  const t = r.ticket
  return <dialog ref={ref} aria-labelledby="confirm-title"
    className="m-auto max-h-[90dvh] w-[min(95%,34rem)] space-y-4 overflow-auto rounded-xl border border-slate-600 bg-slate-900 p-6 text-sm text-slate-200 backdrop:bg-black/75"
    onCancel={e => { e.preventDefault(); if (!busy) dismiss() }}>
    <h2 id="confirm-title" className="text-lg font-semibold">Confirm paper handoff</h2>
    <p className="text-sky-300">Account {t.account} · {t.action} {t.order_id ?? ''} · {t.symbol}</p>
    <p className="text-lg">{t.side} {t.quantity} · {t.kind} {t.price ?? ''}</p>
    <p>Stop-loss {t.stop_loss ?? 'none'} · Take-profit {t.take_profit ?? 'none'}</p>
    <p>{r.provider} · ₹{r.reference} · {new Date(r.as_of).toLocaleString()}<br />
      Lot {r.lot} · Tick ₹{r.tick}</p>
    <dl className="grid grid-cols-[1fr_auto] gap-2 rounded-lg bg-slate-950 p-4 tabular-nums">
      <dt>Budget · available shares</dt><dd>₹{t.cash} · {t.shares}</dd>
      <dt>Other exposure · positions</dt><dd>₹{t.other_exposure} · {t.other_positions}</dd>
      <dt>Loss used</dt><dd>₹{t.loss_used}</dd>
      <dt>Virtual notional</dt><dd>₹{r.notional}</dd>
      <dt>Planned loss</dt><dd>₹{r.estimated_loss}</dd>
      <dt>Estimated maximum new loss</dt><dd>₹{r.maximum_loss}</dd>
    </dl>
    <p>New long exposure only, estimated at the reference or order price before costs.
      Stops can slip. Exits can realize existing losses. Closing or cancelling may remove brackets.</p>
    <p>Tool requested · {r.tool}<br />Valid until {new Date(preview.expires).toLocaleTimeString()}</p>
    {r.provider === 'fixture' ? <p>Fixture rehearsal only. Handoff disabled.</p> :
      <label className="flex items-start gap-2">
        <input type="checkbox" checked={checked} onChange={e => setChecked(e.target.checked)} />
        I verified OAuth, tools, entitlement and this writable personal paper account in my client.
        I approve only this exact handoff. I must confirm again there.
      </label>}
    {expired && <p role="alert">Review expired. Refresh and review again.</p>}
    {error && <p role="alert">{error}</p>}
    <div className="flex flex-wrap gap-3">
      <button className={secondary} disabled={busy} onClick={dismiss}>Back to ticket</button>
      <button className={button} disabled={busy || expired || !checked || !!error} onClick={approve}>Approve handoff</button>
    </div>
  </dialog>
}

function Portfolio({ account }: { account: string }) {
  return <section className={panel}>
    <h2 className={title}>Private portfolio</h2>
    <p>Balances, positions and trades stay in your personal client. Use this read-only request there.</p>
    <textarea readOnly rows={6} className={input} aria-label="Portfolio review request"
      value={'Use only https://mcp.tradingview.com/mcp via OAuth 2.1. No writes. Verify available tools and plan limits. List my personal paper accounts with list_paper_accounts. ' +
        (account ? 'For paper account ' + account + ' only, display get_paper_account_summary, list_paper_positions, list_paper_orders (status=all) and list_paper_trades privately. Never substitute accounts.' : 'Ask me to select an account.')} />
  </section>
}

function message(e: unknown) {
  return e instanceof Error ? e.message : 'Local review unavailable.'
}

export function TradingViewPage() {
  const [accounts, setAccounts] = useState<string[]>([])
  const [account, setAccount] = useState('')
  const [ready, setReady] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [outstanding, setOutstanding] = useState<string | null>(null)
  const [instruction, setInstruction] = useState<{ text: string; expires: string } | null>(null)
  useEffect(() => {
    if (!instruction) return
    const timer = window.setTimeout(() => setInstruction(null),
      Math.max(0, Date.parse(instruction.expires) - Date.now()))
    return () => clearTimeout(timer)
  }, [instruction])
  const [outcome, setOutcome] = useState<Outcome>('unknown')
  const [last, setLast] = useState('')
  const [access, setAccess] = useState('unverified')
  useEffect(() => {
    let active = true
    handoff.status().then(state => {
      if (active) {
        setOutstanding(state.outstanding)
        setReady(true)
      }
    }).catch((e: unknown) => { if (active) setError(message(e)) })
    return () => { active = false }
  }, [])

  function choose(id: string) {
    setAccount(id)
    setAccess('unverified')
    setLast('')
    setOutcome('unknown')
    setError('')
  }

  async function review(ticket: Ticket) {
    setBusy(true)
    setError('')
    try {
      setPreview(await handoff.preview(ticket))
    } catch (e) { setError(message(e)) }
    finally { setBusy(false) }
  }

  async function approve() {
    if (!preview || busy || access !== 'verified') return
    setBusy(true)
    try {
      const result = await handoff.approve(preview)
      setOutstanding(preview.intent)
      setInstruction({ text: result.instruction, expires: preview.expires })
    } catch (e) {
      setReady(false)
      setError(message(e) + ' Reload to check the local lock before any new review. Never resend.')
    } finally {
      setPreview(null)
      setBusy(false)
    }
  }

  async function reconcile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!outstanding || busy) return
    setBusy(true)
    setError('')
    try {
      await handoff.reconcile(outstanding, account, outcome, access)
      setLast(outcome)
      setInstruction(null)
      setOutstanding(null)
      setOutcome('unknown')
      setAccess('unverified')
    } catch (e) { setError(message(e)) }
    finally { setBusy(false) }
  }

  return <div className="space-y-5 text-sm text-slate-300">
    <section className={panel}>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold text-white">TradingView Paper Trading</h1>
        <StatusBadge label="External client only" tone="neutral" />
      </div>
      <p>TradeMind cannot connect or send orders. In your personal MCP client, add
        {' '}<code className="break-all text-sky-300">https://mcp.tradingview.com/mcp</code> via OAuth 2.1.
        Disable training and automatic tool approvals. Never enter passwords or tokens here.</p>
      <a className="inline-block text-sky-300 underline" href="https://www.tradingview.com/mcp/docs/"
        target="_blank" rel="noreferrer">Official setup and terms ↗</a>
    </section>
    {error && <p role="alert" className="rounded-lg bg-red-950 p-4 text-red-100">{error}</p>}
    <div className="grid items-start gap-5 lg:grid-cols-[2fr_3fr]">
      <div className="min-w-0 space-y-5">
        <section className={panel}>
          <h2 className={title}>Paper account</h2>
          <form autoComplete="off" className="space-y-3" onSubmit={e => {
            e.preventDefault()
            const id = String(new FormData(e.currentTarget).get('account'))
            if (!/^[1-9][0-9]{0,18}$/.test(id)) return
            setAccounts([...new Set([...accounts, id])])
            choose(id)
            e.currentTarget.reset()
          }}>
            <fieldset disabled={!ready || busy || !!instruction} className="space-y-3">
              <label>Target paper account ID<input name="account" className={input} required inputMode="numeric" pattern="[1-9][0-9]{0,18}" /></label>
              <button className={secondary}>Select account</button>
              {accounts.length > 0 && <label className="block">Session accounts
                <select className={input} value={account} onChange={e => choose(e.target.value)}>
                  {accounts.map(id => <option key={id}>{id}</option>)}
                </select>
              </label>}
            </fieldset>
          </form>
          <label className="block">Client access · self-reported
            <select className={input} disabled={!account || busy} value={access} onChange={e => { setAccess(e.target.value); setInstruction(null) }}>
              <option value="unverified">Unchecked</option><option value="verified">Checked in client</option>
              <option value="expired">OAuth expired</option><option value="denied">Permission denied</option>
              <option value="limited">Quota reached</option><option value="unavailable">Service unavailable</option>
            </select>
          </label>
          {access !== 'verified' && <p>Check your account, permissions and quota before approval. Stop on errors.</p>}
        </section>
        <Portfolio account={account} />
      </div>
      <div className="min-w-0 space-y-5">
        {last && <p role="status">Last user-reported outcome for {account} · {last}</p>}
        {!ready ? <p role="status">Local guard unavailable or loading. Reviews disabled.</p> :
          outstanding ? <section className={panel}>
            <h2 className={title}>Reconciliation required</h2>
            <p className="break-all">Local intent {outstanding}. No order sent by TradeMind.</p>
            {instruction && access === 'verified' && <label className="block">Private handoff · copy once to your personal client
              <textarea aria-label="Private handoff" className={input} readOnly rows={10} value={instruction.text} />
            </label>}
            {!instruction && <p>Handoff unavailable or expired. Do not reuse an old copy. Check the outcome privately.</p>}
            <p>Review the proposed tool call there and confirm only if every detail matches.
              Check orders, positions and trades for the same account and intent.
              Acceptance is not a fill. If uncertain, never resubmit.</p>
            <form key={account} className="space-y-4" onSubmit={reconcile}>
              <label className="block">User-reported outcome
                <select className={input} value={outcome} onChange={e => setOutcome(e.target.value as Outcome)}>
                  {outcomes.map(value => <option key={value} value={value}>{value}</option>)}
                </select>
              </label>
              <label key={outcome} className="block"><input required type="checkbox" /> I verified the exact account and outcome.
                No pending instruction can still be approved. Working orders remain active.</label>
              <button className={button} disabled={busy || !account || outcome === 'unknown' || outcome === 'pending' ||
                (access !== 'verified' && outcome !== 'not_sent')}>Record my check</button>
            </form>
          </section> : <TicketForm key={account} account={account} busy={busy} onPreview={review} />}
      </div>
    </div>
    {preview && <Confirmation preview={preview} busy={busy}
      error={access === 'verified' ? '' : 'Check client access before approval.'}
      approve={approve} dismiss={() => setPreview(null)} />}
  </div>
}
