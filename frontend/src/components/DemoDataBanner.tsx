import { AlertTriangle } from 'lucide-react'

interface DemoDataBannerProps {
  provider: string
  compact?: boolean
}

export function DemoDataBanner({ provider, compact = false }: DemoDataBannerProps) {
  if (provider !== 'fixture') return null
  return (
    <div
      role="note"
      aria-label="Demonstration data notice"
      className={`flex items-start gap-2.5 rounded-lg border border-amber-500/40 bg-amber-950/40 text-amber-100 ${
        compact ? 'px-3 py-1.5 text-xs' : 'px-4 py-2.5 text-sm'
      }`}
    >
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" aria-hidden="true" />
      <span>
        <strong>Demonstration Data:</strong> Quotes and candles come from the offline{' '}
        <code className="rounded bg-amber-900/60 px-1 py-0.5 font-mono text-[11px]">fixture</code>{' '}
        provider (deterministic synthetic series), not live NSE market prices.
      </span>
    </div>
  )
}
