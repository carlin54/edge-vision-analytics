import { useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { classColor, formatBucket, formatNumber, type Timeseries } from '@/lib/analytics'
import { useElementWidth } from './useElementWidth'

const HEIGHT = 260
const M = { top: 12, right: 72, bottom: 28, left: 40 }

export function niceMax(v: number): number {
  if (v <= 0) return 1
  const exp = Math.pow(10, Math.floor(Math.log10(v)))
  const f = v / exp
  const step = f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10
  return step * exp
}

/** Push labels apart vertically so end labels never overlap (min gap px). */
export function spreadLabels(ys: number[], gap = 14, maxY = Infinity): number[] {
  const order = ys.map((y, i) => ({ y, i })).sort((a, b) => a.y - b.y)
  for (let k = 1; k < order.length; k++) {
    if (order[k].y - order[k - 1].y < gap) order[k].y = order[k - 1].y + gap
  }
  // If the stack ran off the bottom, push it back up from the bottom.
  for (let k = order.length - 1; k >= 0; k--) {
    const limit = k === order.length - 1 ? maxY : order[k + 1].y - gap
    if (order[k].y > limit) order[k].y = limit
  }
  const out = new Array<number>(ys.length)
  order.forEach(({ y, i }) => (out[i] = y))
  return out
}

interface Props {
  data: Timeseries
  metric?: 'objects' | 'events'
}

/**
 * Objects per time bucket, one 2px line per class. Crosshair + tooltip on
 * hover and on keyboard focus (←/→ move), end-of-line direct labels, legend
 * rendered by the parent.
 */
export default function LineChart({ data, metric = 'objects' }: Props) {
  const [ref, width] = useElementWidth<HTMLDivElement>()
  const [active, setActive] = useState<number | null>(null)
  const svgRef = useRef<SVGSVGElement>(null)
  const n = data.buckets.length
  const innerW = Math.max(10, width - M.left - M.right)
  const innerH = HEIGHT - M.top - M.bottom

  const yMax = useMemo(
    () => niceMax(Math.max(0, ...data.series.flatMap((s) => s[metric]))),
    [data, metric],
  )
  const x = (i: number) => M.left + (n <= 1 ? innerW / 2 : (i / (n - 1)) * innerW)
  const y = (v: number) => M.top + innerH - (v / yMax) * innerH
  const yTicks = [0, yMax / 2, yMax]
  const xTickEvery = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(innerW / 80))))

  const endYs = spreadLabels(data.series.map((s) => y(s[metric][n - 1] ?? 0)), 14, M.top + innerH)

  const indexFromPointer = (e: PointerEvent<SVGRectElement>) => {
    const box = svgRef.current?.getBoundingClientRect()
    if (!box || n === 0) return null
    const px = e.clientX - box.left - M.left
    return Math.min(n - 1, Math.max(0, Math.round((px / innerW) * (n - 1))))
  }
  const onKey = (e: KeyboardEvent<SVGSVGElement>) => {
    if (e.key === 'ArrowRight') setActive((a) => Math.min(n - 1, (a ?? -1) + 1))
    else if (e.key === 'ArrowLeft') setActive((a) => Math.max(0, (a ?? n) - 1))
    else if (e.key === 'Escape') setActive(null)
    else return
    e.preventDefault()
  }

  const tooltipRows =
    active === null
      ? []
      : [...data.series]
          .map((s) => ({ cls: s.cls, v: s[metric][active] }))
          .sort((a, b) => b.v - a.v)

  return (
    <div ref={ref} className="relative" data-testid="line-chart">
      {width > 0 && (
        <svg
          ref={svgRef}
          width={width}
          height={HEIGHT}
          role="img"
          aria-label={`${metric === 'objects' ? 'Objects' : 'Events'} over time by class. Use left and right arrow keys to read values.`}
          tabIndex={0}
          onKeyDown={onKey}
          onBlur={() => setActive(null)}
          className="focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 rounded"
        >
          {yTicks.map((t) => (
            <g key={t}>
              <line x1={M.left} x2={M.left + innerW} y1={y(t)} y2={y(t)}
                stroke={t === 0 ? '#c2c2c2' : '#e7e7e7'} strokeWidth={1} />
              <text x={M.left - 6} y={y(t)} dy="0.32em" textAnchor="end" fontSize={11} fill="#666666">
                {formatNumber(t)}
              </text>
            </g>
          ))}
          {data.buckets.map((b, i) =>
            i % xTickEvery === 0 ? (
              <text key={b} x={x(i)} y={HEIGHT - 8} textAnchor="middle" fontSize={11} fill="#666666">
                {formatBucket(b, data.window.bucket)}
              </text>
            ) : null,
          )}
          {data.series.map((s) => (
            <polyline
              key={s.cls}
              data-series={s.cls}
              fill="none"
              stroke={classColor(s.cls)}
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
              points={s[metric].map((v, i) => `${x(i)},${y(v)}`).join(' ')}
            />
          ))}
          {data.series.map((s, k) => (
            <text key={s.cls} x={M.left + innerW + 8} y={endYs[k]} dy="0.32em" fontSize={12} fill="#191919">
              {s.cls}
            </text>
          ))}
          {active !== null && (
            <g pointerEvents="none">
              <line x1={x(active)} x2={x(active)} y1={M.top} y2={M.top + innerH} stroke="#666666" strokeWidth={1} />
              {data.series.map((s) => (
                <circle key={s.cls} cx={x(active)} cy={y(s[metric][active])} r={4}
                  fill={classColor(s.cls)} stroke="#ffffff" strokeWidth={2} />
              ))}
            </g>
          )}
          <rect
            x={M.left}
            y={M.top}
            width={innerW}
            height={innerH}
            fill="transparent"
            onPointerMove={(e) => setActive(indexFromPointer(e))}
            onPointerLeave={() => setActive(null)}
          />
        </svg>
      )}
      {active !== null && (
        <div
          role="status"
          data-testid="chart-tooltip"
          className="absolute top-2 bg-white border border-gray-300 rounded shadow px-3 py-2 text-xs pointer-events-none"
          style={{ left: Math.min(x(active) + 12, Math.max(0, width - 170)) }}
        >
          <div className="text-gray-600 mb-1">{formatBucket(data.buckets[active], data.window.bucket)} UTC</div>
          {tooltipRows.map((r) => (
            <div key={r.cls} className="flex items-center gap-2">
              <span className="inline-block w-3 h-0.5" style={{ background: classColor(r.cls) }} />
              <span className="font-semibold text-gray-900 tabular-nums">{formatNumber(r.v)}</span>
              <span className="text-gray-600">{r.cls}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
