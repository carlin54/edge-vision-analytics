import { useState } from 'react'
import { formatHour, formatNumber } from '@/lib/analytics'

/**
 * Objects by hour of day (UTC), one column per hour in a single hue
 * (magnitude, not identity). The peak hour is labelled directly; every
 * column has a focusable hit area with its value in a tooltip.
 */
export default function HourColumns({ hours, peak }: { hours: number[]; peak: number | null }) {
  const [active, setActive] = useState<number | null>(null)
  const max = Math.max(1, ...hours)
  return (
    <div data-testid="hour-columns">
      <div className="relative flex items-end gap-0.5 h-32 border-b border-gray-400">
        {hours.map((v, h) => (
          <button
            key={h}
            type="button"
            aria-label={`${formatHour(h)}: ${formatNumber(v)} objects`}
            className="flex-1 h-full flex items-end focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
            onPointerEnter={() => setActive(h)}
            onPointerLeave={() => setActive(null)}
            onFocus={() => setActive(h)}
            onBlur={() => setActive(null)}
          >
            <span
              className="w-full rounded-t"
              style={{
                height: `${(v / max) * 100}%`,
                minHeight: v ? 2 : 0,
                background: h === active ? '#1757ac' : '#2370cd',
              }}
            />
          </button>
        ))}
        {active !== null && (
          <div role="status" className="absolute -top-8 left-1/2 -translate-x-1/2 bg-white border border-gray-300 rounded shadow px-2 py-1 text-xs pointer-events-none whitespace-nowrap">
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
