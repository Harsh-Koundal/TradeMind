export type BadgeTone = 'ok' | 'warn' | 'error' | 'neutral' | 'paper' | 'demo' | 'sim'

interface StatusBadgeProps {
  label: string
  tone: BadgeTone
}

const TONE_CLASSES: Record<BadgeTone, string> = {
  ok: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300',
  warn: 'border-amber-500/40 bg-amber-500/15 text-amber-200',
  error: 'border-rose-500/40 bg-rose-500/15 text-rose-300',
  neutral: 'border-slate-700 bg-slate-800/80 text-slate-300',
  paper: 'border-sky-500/50 bg-sky-500/20 text-sky-100',
  demo: 'border-amber-400/50 bg-amber-500/20 text-amber-100',
  sim: 'border-violet-500/40 bg-violet-500/15 text-violet-200',
}

export function StatusBadge({ label, tone }: StatusBadgeProps) {
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-full border px-2.5 py-0.5 text-[11px] font-semibold tracking-wide uppercase ${TONE_CLASSES[tone]}`}
    >
      {label}
    </span>
  )
}
