import { formatInr } from '../../utils/format'

interface PnlBarItem {
  label: string
  value: number
}

interface PnlBarChartProps {
  items: PnlBarItem[]
  title: string
}

export function PnlBarChart({ items, title }: PnlBarChartProps) {
  if (items.length === 0) {
    return (
      <div className="flex h-44 items-center justify-center rounded-xl border border-dashed border-slate-700 bg-slate-900/40 text-sm text-slate-400">
        No P&amp;L bars to display yet.
      </div>
    )
  }

  const maxAbs = Math.max(...items.map((i) => Math.abs(i.value)), 1)
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <h3 className="mb-3 text-sm font-semibold text-white">{title}</h3>
      <ul className="space-y-2.5">
        {items.map((item) => {
          const pct = Math.min(100, (Math.abs(item.value) / maxAbs) * 100)
          const positive = item.value >= 0
          return (
            <li key={item.label} className="grid grid-cols-[110px_1fr_96px] items-center gap-3 text-xs">
              <span className="truncate font-medium text-slate-200">{item.label}</span>
              <div className="h-3 overflow-hidden rounded-full bg-slate-800">
                <div
                  className={`h-full rounded-full ${positive ? 'bg-emerald-500' : 'bg-rose-500'}`}
                  style={{ width: `${Math.max(2, pct)}%` }}
                />
              </div>
              <span className={`text-right font-mono ${positive ? 'text-emerald-300' : 'text-rose-300'}`}>
                {formatInr(item.value)}
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
