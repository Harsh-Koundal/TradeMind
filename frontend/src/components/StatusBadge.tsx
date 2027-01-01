export type BadgeTone = 'ok' | 'warn' | 'error' | 'neutral' | 'paper'

interface StatusBadgeProps {
  label: string
  tone: BadgeTone
}

const TONE_CLASSES: Record<BadgeTone, string> = {
  ok: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300',
  warn: 'border-amber-500/40 bg-amber-500/15 text-amber-300',
  error: 'border-rose-500/40 bg-rose-500/15 text-rose-300',
  neutral: 'border-slate-700 bg-slate-800/80 text-slate-300',
  paper: 'border-sky-500/40 bg-sky-500/15 text-sky-200',
}

export function StatusBadge({ label, tone }: StatusBadgeProps) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold tracking-wide uppercase ${TONE_CLASSES[tone]}`}
    >
      {label}
    </span>
  )
}
