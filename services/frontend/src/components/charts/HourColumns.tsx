import { useState, type KeyboardEvent } from 'react'
import { formatHour, formatNumber } from '@/lib/analytics'

/**
 * Objects by hour of day (UTC), one column per hour in a single hue
 * (magnitude, not identity). One focusable chart: ←/→ step through hours on
 * keyboard, hover does the same with the pointer, and the peak hour is stated
 * in text below.
 */
export default function HourColumns({ hours, peak }: { hours: number[]; peak: number | null }) {
  const [active, setActive] = useState<number | null>(null)
  const max = Math.max(1, ...hours)
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'ArrowRight') setActive((a) => Math.min(23, (a ?? -1) + 1))
    else if (e.key === 'ArrowLeft') setActive((a) => Math.max(0, (a ?? 24) - 1))
    else if (e.key === 'Escape') setActive(null)
    else return
    e.preventDefault()
  }
  return (
    <div data-testid="hour-columns">
      <div
        role="img"
        tabIndex={0}
        aria-label="Objects by hour of day, UTC. Use left and right arrow keys to read each hour."
        onKeyDown={onKey}
        onBlur={() => setActive(null)}
        onPointerLeave={() => setActive(null)}
        className="relative flex items-end gap-0.5 h-32 border-b border-gray-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
      >
        {hours.map((v, h) => (
          <span key={h} className="flex-1 h-full flex items-end" onPointerEnter={() => setActive(h)}>
            <span
              className="w-full rounded-t"
              style={{ height: `${(v / max) * 100}%`, minHeight: v ? 2 : 0, background: h === active ? '#1757ac' : '#2370cd' }}
            />
          </span>
        ))}
        {active !== null && (
          <div role="status" data-testid="hour-tooltip" className="absolute -top-8 left-1/2 -translate-x-1/2 bg-white border border-gray-300 rounded shadow px-2 py-1 text-xs pointer-events-none whitespace-nowrap">
            <span className="font-semibold tabular-nums">{formatNumber(hours[active])}</span>{' '}
            <span className="text-gray-600">objects, {formatHour(active)} UTC</span>
          </div>
        )}
      </div>
      <div className="flex justify-between text-xs text-gray-600 mt-1">
        <span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>24:00</span>
      </div>
      <p className="text-sm text-gray-700 mt-2" data-testid="peak-hour">
        {peak === null ? 'No activity yet.' : <>Busiest hour: <strong>{formatHour(peak)} UTC</strong></>}
      </p>
    </div>
  )
}
