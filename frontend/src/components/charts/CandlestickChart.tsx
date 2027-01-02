import { useMemo, useState } from 'react'
import type { CandleBar } from '../../types/trading'
import { formatIst, formatNum } from '../../utils/format'

interface CandlestickChartProps {
  candles: CandleBar[]
  showEma9?: boolean
  showEma21?: boolean
  showSma20?: boolean
  showVolume?: boolean
}

function calcSma(values: number[], period: number): Array<number | null> {
  const out: Array<number | null> = Array.from({ length: values.length }, () => null)
  let sum = 0
  for (let i = 0; i < values.length; i += 1) {
    sum += values[i] ?? 0
    if (i >= period) sum -= values[i - period] ?? 0
    if (i >= period - 1) out[i] = sum / period
  }
  return out
}

function calcEma(values: number[], period: number): Array<number | null> {
  const out: Array<number | null> = Array.from({ length: values.length }, () => null)
  if (values.length < period) return out
  const k = 2 / (period + 1)
  let seed = 0
  for (let i = 0; i < period; i += 1) seed += values[i] ?? 0
  let prev = seed / period
  out[period - 1] = prev
  for (let i = period; i < values.length; i += 1) {
    prev = (values[i] ?? 0) * k + prev * (1 - k)
    out[i] = prev
  }
  return out
}

export function CandlestickChart({
  candles,
  showEma9 = true,
  showEma21 = true,
  showSma20 = false,
  showVolume = true,
}: CandlestickChartProps) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const parsed = useMemo(() => {
    const visible = candles.slice(-90)
    const closes = visible.map((c) => Number(c.close))
    const highs = visible.map((c) => Number(c.high))
    const lows = visible.map((c) => Number(c.low))
    const vols = visible.map((c) => c.volume)

    const minP = lows.length ? Math.min(...lows) : 0
    const maxP = highs.length ? Math.max(...highs) : 1
    const pad = Math.max((maxP - minP) * 0.08, 0.5)
    const maxV = vols.length ? Math.max(...vols, 1) : 1

    return {
      bars: visible,
      closes,
      ema9: calcEma(closes, 9),
      ema21: calcEma(closes, 21),
      sma20: calcSma(closes, 20),
      yMin: minP - pad,
      yMax: maxP + pad,
      maxV,
    }
  }, [candles])

  if (parsed.bars.length === 0) {
    return (
      <div className="flex h-72 items-center justify-center rounded-xl border border-dashed border-slate-700 bg-slate-900/40 text-sm text-slate-400">
        No candle data loaded for this symbol. Click “Sync Candles” to fetch from the active provider.
      </div>
    )
  }

  const width = 920
  const height = showVolume ? 380 : 300
  const padL = 62
  const padR = 16
  const padT = 18
  const priceH = 240
  const volTop = 278
  const volH = 72
  const plotW = width - padL - padR
  const stepX = plotW / parsed.bars.length
  const bodyW = Math.max(2, Math.min(12, stepX * 0.65))

  const yPrice = (price: number) =>
    padT + ((parsed.yMax - price) / Math.max(parsed.yMax - parsed.yMin, 1e-6)) * priceH

  const linePath = (series: Array<number | null>) => {
    let d = ''
    let started = false
    series.forEach((v, i) => {
      if (v === null) return
      const x = padL + i * stepX + stepX / 2
      const y = yPrice(v)
      d += started ? ` L ${x.toFixed(1)} ${y.toFixed(1)}` : `M ${x.toFixed(1)} ${y.toFixed(1)}`
      started = true
    })
    return d
  }

  const activeIdx = hoverIdx !== null && hoverIdx < parsed.bars.length ? hoverIdx : parsed.bars.length - 1
  const activeBar = parsed.bars[activeIdx]

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      {activeBar ? (
        <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-300">
          <span className="font-mono text-slate-400">{formatIst(activeBar.open_time)}</span>
          <span>O: <strong className="font-mono text-white">{formatNum(activeBar.open)}</strong></span>
          <span>H: <strong className="font-mono text-emerald-300">{formatNum(activeBar.high)}</strong></span>
          <span>L: <strong className="font-mono text-rose-300">{formatNum(activeBar.low)}</strong></span>
          <span>C: <strong className="font-mono text-white">{formatNum(activeBar.close)}</strong></span>
          <span>V: <strong className="font-mono text-sky-300">{activeBar.volume.toLocaleString('en-IN')}</strong></span>
        </div>
      ) : null}

      <div className="overflow-x-auto">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={`Candlestick chart with ${parsed.bars.length} bars`}
          className="h-auto min-w-[600px] w-full select-none"
          onMouseLeave={() => setHoverIdx(null)}
        >
          {/* Grid lines & Y-axis labels */}
          {[0, 0.25, 0.5, 0.75, 1].map((t) => {
            const p = parsed.yMax - (parsed.yMax - parsed.yMin) * t
            const y = padT + t * priceH
            return (
              <g key={t}>
                <line x1={padL} x2={width - padR} y1={y} y2={y} stroke="#1e293b" strokeWidth="1" />
                <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="10" fill="#94a3b8">
                  {formatNum(p, 1)}
                </text>
              </g>
            )
          })}

          {/* Candles */}
          {parsed.bars.map((bar, i) => {
            const o = Number(bar.open)
            const h = Number(bar.high)
            const l = Number(bar.low)
            const c = Number(bar.close)
            const bullish = c >= o
            const color = bullish ? '#10b981' : '#f43f5e'
            const cx = padL + i * stepX + stepX / 2
            const topY = yPrice(Math.max(o, c))
            const botY = yPrice(Math.min(o, c))
            const rectH = Math.max(1.5, botY - topY)
            const volBarH = (bar.volume / parsed.maxV) * volH

            return (
              <g key={bar.open_time} onMouseEnter={() => setHoverIdx(i)}>
                {hoverIdx === i ? (
                  <line
                    x1={cx}
                    x2={cx}
                    y1={padT}
                    y2={showVolume ? volTop + volH : padT + priceH}
                    stroke="#38bdf8"
                    strokeDasharray="3 3"
                    strokeWidth="1"
                    opacity="0.5"
                  />
                ) : null}
                <line x1={cx} x2={cx} y1={yPrice(h)} y2={yPrice(l)} stroke={color} strokeWidth="1.2" />
                <rect
                  x={cx - bodyW / 2}
                  y={topY}
                  width={bodyW}
                  height={rectH}
                  fill={color}
                  rx="0.5"
                />
                {showVolume ? (
                  <rect
                    x={cx - bodyW / 2}
                    y={volTop + (volH - volBarH)}
                    width={bodyW}
                    height={Math.max(1, volBarH)}
                    fill={color}
                    opacity="0.35"
                  />
                ) : null}
                <rect x={padL + i * stepX} y={padT} width={stepX} height={height - padT} fill="transparent" />
              </g>
            )
          })}

          {/* Overlay lines */}
          {showEma9 ? (
            <path d={linePath(parsed.ema9)} fill="none" stroke="#38bdf8" strokeWidth="1.6" />
          ) : null}
          {showEma21 ? (
            <path d={linePath(parsed.ema21)} fill="none" stroke="#f59e0b" strokeWidth="1.6" />
          ) : null}
          {showSma20 ? (
            <path
              d={linePath(parsed.sma20)}
              fill="none"
              stroke="#a78bfa"
              strokeWidth="1.5"
              strokeDasharray="4 3"
            />
          ) : null}
          {showVolume ? (
            <text x={padL - 8} y={volTop + 10} textAnchor="end" fontSize="9" fill="#64748b">
              VOL
            </text>
          ) : null}
        </svg>
      </div>

      <div className="mt-2 flex flex-wrap gap-4 text-[11px] text-slate-400">
        {showEma9 ? <span className="text-sky-300">● EMA 9</span> : null}
        {showEma21 ? <span className="text-amber-300">● EMA 21</span> : null}
        {showSma20 ? <span className="text-violet-300">● SMA 20</span> : null}
        <span className="ml-auto">Showing last {parsed.bars.length} candles</span>
      </div>
    </div>
  )
}
