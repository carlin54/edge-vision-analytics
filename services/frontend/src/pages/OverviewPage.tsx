import { useCallback, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import LineChart from '@/components/charts/LineChart'
import BarList from '@/components/charts/BarList'
import HourColumns from '@/components/charts/HourColumns'
import { useWebSocket } from '@/hooks/useWebSocket'
import {
  RANGES,
  classColor,
  fetchFacets,
  fetchSummary,
  fetchTimeseries,
  formatBucket,
  formatHour,
  formatNumber,
  sortClasses,
  type Filters,
  type LiveEvent,
  type Timeseries,
} from '@/lib/analytics'

const LIVE_LIMIT = 8

function useFilters(): [Filters, (patch: Partial<Filters>) => void] {
  const [params, setParams] = useSearchParams()
  const filters: Filters = {
    range: params.get('range') || '24h',
    camera: params.get('camera') || '',
    classes: (params.get('cls') || '').split(',').filter(Boolean),
    until: params.get('until') || undefined,
  }
  const update = (patch: Partial<Filters>) => {
    const next = { ...filters, ...patch }
    const p = new URLSearchParams()
    if (next.range !== '24h') p.set('range', next.range)
    if (next.camera) p.set('camera', next.camera)
    if (next.classes.length) p.set('cls', next.classes.join(','))
    if (next.until) p.set('until', next.until)
    setParams(p, { replace: true })
  }
  return [filters, update]
}

function StatTile({ label, value, sub, testId }: { label: string; value: string; sub?: string; testId: string }) {
  return (
    <div className="bg-white rounded shadow p-4" data-testid={testId}>
      <div className="text-sm text-gray-600">{label}</div>
      <div className="text-3xl font-semibold text-gray-900 tabular-nums mt-1">{value}</div>
      {sub && <div className="text-xs text-gray-600 mt-1">{sub}</div>}
    </div>
  )
}

function Legend({ classes }: { classes: string[] }) {
  return (
    <ul className="flex flex-wrap gap-4 text-sm text-gray-700" aria-label="Legend" data-testid="legend">
      {classes.map((c) => (
        <li key={c} className="flex items-center gap-1.5">
          <span className="inline-block w-4 h-0.5" style={{ background: classColor(c) }} />
          {c}
        </li>
      ))}
    </ul>
  )
}

function SeriesTable({ data }: { data: Timeseries }) {
  const rows = data.buckets
    .map((b, i) => ({ b, values: data.series.map((s) => s.objects[i]) }))
    .filter((r) => r.values.some((v) => v > 0))
  return (
    <div className="max-h-64 overflow-auto" data-testid="series-table" tabIndex={0} role="region" aria-label="Objects per time bucket, table">
      <table className="w-full text-sm">
        <caption className="sr-only">Objects per time bucket by class</caption>
        <thead className="sticky top-0 bg-white">
          <tr className="text-left text-gray-600">
            <th scope="col" className="py-1 pr-4 font-medium">Time (UTC)</th>
            {data.series.map((s) => (
              <th scope="col" key={s.cls} className="py-1 pr-4 font-medium text-right">{s.cls}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.b} className="border-t border-gray-100">
              <th scope="row" className="py-1 pr-4 font-normal text-gray-700">{formatBucket(r.b, data.window.bucket)}</th>
              {r.values.map((v, i) => (
                <td key={i} className="py-1 pr-4 text-right tabular-nums">{formatNumber(v)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="text-sm text-gray-600 py-2">No detections in this window.</p>}
    </div>
  )
}

export default function OverviewPage() {
  const [filters, setFilters] = useFilters()
  const [showTable, setShowTable] = useState(false)
  const [live, setLive] = useState<LiveEvent[]>([])
  const pinned = Boolean(filters.until)
  const refetchInterval = pinned ? false : 15000

  const summary = useQuery({ queryKey: ['summary', filters], queryFn: () => fetchSummary(filters), refetchInterval })
  const series = useQuery({ queryKey: ['timeseries', filters], queryFn: () => fetchTimeseries(filters), refetchInterval })
  const facets = useQuery({ queryKey: ['facets'], queryFn: fetchFacets, refetchInterval: 60000 })

  const onLive = useCallback((e: LiveEvent) => setLive((prev) => [e, ...prev].slice(0, LIVE_LIMIT)), [])
  const { connected } = useWebSocket<LiveEvent>(pinned ? null : '/ws/events/', onLive)

  const allClasses = useMemo(() => sortClasses(facets.data?.classes ?? []), [facets.data])
  const toggleClass = (c: string) => {
    const active = filters.classes.length ? filters.classes : allClasses
    const next = active.includes(c) ? active.filter((x) => x !== c) : [...active, c]
    setFilters({ classes: next.length === allClasses.length ? [] : next })
  }
  const isOn = (c: string) => !filters.classes.length || filters.classes.includes(c)

  const s = summary.data
  const ts = series.data
  const seriesClasses = sortClasses(ts?.series.map((x) => x.cls) ?? [])
  const orderedSeries = ts ? { ...ts, series: seriesClasses.map((c) => ts.series.find((x) => x.cls === c)!) } : undefined
  const topCamera = s?.by_camera[0]
  const error = summary.error || series.error

  return (
    <div className="space-y-6" data-testid="overview-page">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Overview</h1>
          <p className="text-sm text-gray-600">
            Rabbits, cars, cats and dogs seen by your cameras.{' '}
            {pinned ? (
              <span data-testid="pinned-note">
                Window pinned to {new Date(filters.until!).toISOString().slice(0, 16).replace('T', ' ')} UTC.{' '}
                <button className="underline text-blue-700" onClick={() => setFilters({ until: undefined })}>
                  Show live
                </button>
              </span>
            ) : (
              <span data-testid="live-status">{connected ? 'Live updates on.' : 'Connecting to live updates…'}</span>
            )}
          </p>
        </div>
      </header>

      <section aria-label="Filters" className="flex flex-wrap items-center gap-4 bg-white rounded shadow p-3" data-testid="filters">
        <div role="group" aria-label="Time range" className="inline-flex rounded border border-gray-300 overflow-hidden">
          {RANGES.map((r) => (
            <button
              key={r}
              type="button"
              aria-pressed={filters.range === r}
              data-testid={`range-${r}`}
              onClick={() => setFilters({ range: r })}
              className={`px-3 min-h-[36px] text-sm ${filters.range === r ? 'bg-blue-700 text-white' : 'bg-white text-gray-800 hover:bg-gray-100'}`}
            >
              {r}
            </button>
          ))}
        </div>
        <label className="text-sm text-gray-700 flex items-center gap-2">
          Camera
          <select
            data-testid="camera-select"
            value={filters.camera}
            onChange={(e) => setFilters({ camera: e.target.value })}
            className="border border-gray-300 rounded px-2 min-h-[36px] bg-white"
          >
            <option value="">All cameras</option>
            {facets.data?.cameras.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
        </label>
        <fieldset className="flex flex-wrap items-center gap-2">
          <legend className="sr-only">Classes</legend>
          {allClasses.map((c) => (
            <label key={c} className={`flex items-center gap-1.5 text-sm px-2 min-h-[36px] rounded border cursor-pointer ${isOn(c) ? 'border-gray-400 bg-white' : 'border-gray-200 bg-gray-100 text-gray-600'}`}>
              <input type="checkbox" checked={isOn(c)} onChange={() => toggleClass(c)} data-testid={`class-${c}`} />
              <span className="inline-block w-2.5 h-2.5 rounded-sm" style={{ background: classColor(c) }} aria-hidden />
              {c}
            </label>
          ))}
        </fieldset>
      </section>

      {error && (
        <div role="alert" className="bg-red-50 border border-red-300 text-red-800 rounded p-3 text-sm">
          Couldn't load analytics: {String((error as Error).message)}
        </div>
      )}

      <section aria-label="Key numbers" className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatTile testId="kpi-objects" label="Objects seen" value={s ? formatNumber(s.totals.objects) : '–'}
          sub="Distinct tracked animals and vehicles" />
        <StatTile testId="kpi-events" label="Events" value={s ? formatNumber(s.totals.events) : '–'}
          sub="Enter, exit and line-crossing events" />
        <StatTile testId="kpi-cameras" label="Active cameras" value={s ? formatNumber(s.totals.cameras) : '–'}
          sub={topCamera ? `Busiest: ${topCamera.camera_id}` : undefined} />
        <StatTile testId="kpi-peak" label="Busiest hour" value={s?.peak_hour != null ? formatHour(s.peak_hour).slice(0, 5) : '–'}
          sub="UTC, by objects seen" />
      </section>

      <section className="bg-white rounded shadow p-4" aria-labelledby="ts-title">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <h2 id="ts-title" className="font-semibold">Objects over time</h2>
          <div className="flex items-center gap-4">
            {orderedSeries && <Legend classes={seriesClasses} />}
            <button
              type="button"
              className="text-sm text-blue-700 underline min-h-[24px]"
              onClick={() => setShowTable((v) => !v)}
              aria-expanded={showTable}
              data-testid="toggle-table"
            >
              {showTable ? 'Show chart' : 'Show table'}
            </button>
          </div>
        </div>
        {!orderedSeries ? (
          <div className="h-[260px] animate-pulse bg-gray-100 rounded" />
        ) : showTable ? (
          <SeriesTable data={orderedSeries} />
        ) : orderedSeries.series.length ? (
          <LineChart data={orderedSeries} />
        ) : (
          <p className="text-sm text-gray-600 h-[260px] flex items-center justify-center" data-testid="empty-chart">
            No detections in this window. Start an edge node or seed demo data (see the user guide).
          </p>
        )}
      </section>

      <div className="grid lg:grid-cols-3 gap-6">
        <section className="bg-white rounded shadow p-4" aria-labelledby="cls-title">
          <h2 id="cls-title" className="font-semibold mb-3">By class</h2>
          <BarList
            testId="class-bars"
            items={sortClasses(s?.by_class.map((c) => c.cls) ?? []).map((cls) => {
              const row = s!.by_class.find((c) => c.cls === cls)!
              return {
                key: cls,
                label: cls,
                value: row.objects,
                color: classColor(cls),
                detail: `${formatNumber(row.events)} events${row.avg_score != null ? `, mean confidence ${row.avg_score.toFixed(2)}` : ''}`,
              }
            })}
          />
        </section>

        <section className="bg-white rounded shadow p-4" aria-labelledby="hour-title">
          <h2 id="hour-title" className="font-semibold mb-3">Time of day</h2>
          {s && <HourColumns hours={s.by_hour_of_day} peak={s.peak_hour} />}
        </section>

        <section className="bg-white rounded shadow p-4" aria-labelledby="live-title">
          <h2 id="live-title" className="font-semibold mb-3">Live detections</h2>
          {pinned ? (
            <p className="text-sm text-gray-600">Live feed is paused while the window is pinned.</p>
          ) : live.length === 0 ? (
            <p className="text-sm text-gray-600" data-testid="live-empty">Waiting for the next detection…</p>
          ) : (
            <ul className="space-y-2" data-testid="live-feed" aria-live="polite">
              {live.map((e, i) => {
                const cls = e.class ?? e.cls ?? 'unknown'
                return (
                  <li key={`${e.tracker_id}-${e.event_type}-${i}`} className="flex items-center gap-2 text-sm">
                    <span className="inline-block w-2.5 h-2.5 rounded-sm shrink-0" style={{ background: classColor(cls) }} aria-hidden />
                    <span className="font-medium">{cls}</span>
                    <span className="text-gray-600">{e.event_type.replace('_', ' ')} · {e.camera_id}</span>
                    {e.score != null && <span className="ml-auto tabular-nums text-gray-700">{e.score.toFixed(2)}</span>}
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      </div>

      <section className="bg-white rounded shadow p-4" aria-labelledby="cam-title">
        <h2 id="cam-title" className="font-semibold mb-3">By camera</h2>
        {/* Data tables may scroll sideways on narrow screens (WCAG 1.4.10 exception). */}
        <div className="overflow-x-auto" tabIndex={0} role="region" aria-labelledby="cam-title">
        <table className="w-full text-sm" data-testid="camera-table">
          <thead>
            <tr className="text-left text-gray-600">
              <th scope="col" className="py-1 pr-4 font-medium">Camera</th>
              {sortClasses(s?.by_class.map((c) => c.cls) ?? []).map((c) => (
                <th scope="col" key={c} className="py-1 pr-4 font-medium text-right">{c}</th>
              ))}
              <th scope="col" className="py-1 pr-4 font-medium text-right">Objects</th>
              <th scope="col" className="py-1 font-medium text-right">Events</th>
            </tr>
          </thead>
          <tbody>
            {s?.by_camera.map((row) => (
              <tr key={row.camera_id} className="border-t border-gray-100">
                <th scope="row" className="py-1.5 pr-4 font-normal">
                  <button type="button" className="underline text-blue-700 min-h-[24px]" onClick={() => setFilters({ camera: row.camera_id })}>
                    {row.camera_id}
                  </button>
                </th>
                {sortClasses(s.by_class.map((c) => c.cls)).map((c) => (
                  <td key={c} className="py-1.5 pr-4 text-right tabular-nums">{formatNumber(row.by_class[c] ?? 0)}</td>
                ))}
                <td className="py-1.5 pr-4 text-right tabular-nums font-semibold">{formatNumber(row.objects)}</td>
                <td className="py-1.5 text-right tabular-nums">{formatNumber(row.events)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </section>
    </div>
  )
}
