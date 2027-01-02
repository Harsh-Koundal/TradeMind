import { formatInr } from '../../utils/format'

interface EquityPoint {
  at: string
  equity: string
}

interface EquityCurveChartProps {
  points: EquityPoint[]
  label: string
}

export function EquityCurveChart({ points, label }: EquityCurveChartProps) {
  if (points.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center rounded-xl border border-dashed border-slate-700 bg-slate-900/40 text-sm text-slate-400">
        No equity curve points available yet.
      </div>
    )
  }

  const values = points.map((p) => Number(p.equity))
  const minV = Math.min(...values)
  const maxV = Math.max(...values)
  const pad = Math.max((maxV - minV) * 0.1, 1)
  const lo = minV - pad
  const hi = maxV + pad
  const width = 760
  const height = 210
  const padL = 72
  const padR = 16
  const padT = 16
  const plotW = width - padL - padR
  const plotH = height - 42

  const xAt = (idx: number) =>
    points.length === 1 ? padL + plotW / 2 : padL + (idx / (points.length - 1)) * plotW
  const yAt = (v: number) => padT + ((hi - v) / Math.max(hi - lo, 1e-6)) * plotH

  const d = values
    .map((v, i) => `${i === 0 ? 'M' : 'L'} ${xAt(i).toFixed(1)} ${yAt(v).toFixed(1)}`)
    .join(' ')
  const areaD = `${d} L ${xAt(values.length - 1).toFixed(1)} ${(padT + plotH).toFixed(1)} L ${xAt(0).toFixed(1)} ${(padT + plotH).toFixed(1)} Z`
  const lastVal = values[values.length - 1] ?? 0
  const firstVal = values[0] ?? 0
  const stroke = lastVal >= firstVal ? '#10b981' : '#f43f5e'

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <div className="mb-2 flex items-center justify-between text-xs text-slate-400">
        <span className="font-medium text-slate-200">{label}</span>
        <span>
          Start: <strong className="text-slate-200">{formatInr(firstVal)}</strong> · End:{' '}
          <strong className={lastVal >= firstVal ? 'text-emerald-300' : 'text-rose-300'}>
            {formatInr(lastVal)}
          </strong>
        </span>
      </div>
      <div className="overflow-x-auto">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label} className="h-auto w-full min-w-[460px]">
          {[0, 0.5, 1].map((t) => {
            const v = hi - (hi - lo) * t
            const y = padT + t * plotH
            return (
              <g key={t}>
                <line x1={padL} x2={width - padR} y1={y} y2={y} stroke="#1e293b" strokeWidth="1" />
                <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="10" fill="#94a3b8">
                  {formatInr(v)}
                </text>
              </g>
            )
          })}
          <path d={areaD} fill={stroke} opacity="0.12" />
          <path d={d} fill="none" stroke={stroke} strokeWidth="2" />
        </svg>
      </div>
    </div>
  )
}
