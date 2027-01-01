import { StatusBadge, type BadgeTone } from './StatusBadge'

interface StatusCardProps {
  title: string
  value: string
  detail: string
  badgeLabel: string
  badgeTone: BadgeTone
}

export function StatusCard({ title, value, detail, badgeLabel, badgeTone }: StatusCardProps) {
  return (
    <section
      aria-label={title}
      className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-5 shadow-sm"
    >
      <div className="flex items-start justify-between gap-3">
        <h2 className="text-sm font-medium text-slate-400">{title}</h2>
        <StatusBadge label={badgeLabel} tone={badgeTone} />
      </div>
      <p className="text-xl font-semibold tracking-tight text-slate-100">{value}</p>
      <p className="text-sm leading-relaxed text-slate-400">{detail}</p>
    </section>
  )
}
