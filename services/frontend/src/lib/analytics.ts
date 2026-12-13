import { apiFetch } from '@/lib/api'

export interface Window {
  start: string
  end: string
  bucket: 'minute' | 'hour' | 'day'
  range: string
}

export interface ClassRow {
  cls: string
  events: number
  objects: number
  avg_score: number | null
}

export interface CameraRow {
  camera_id: string
  events: number
  objects: number
  by_class: Record<string, number>
}

export interface Summary {
  window: Window
  totals: { events: number; objects: number; cameras: number; classes: number }
  by_class: ClassRow[]
  by_camera: CameraRow[]
  by_event_type: { event_type: string; events: number }[]
  by_hour_of_day: number[]
  peak_hour: number | null
}

export interface Series {
  cls: string
  objects: number[]
  events: number[]
}

export interface Timeseries {
  window: Window
  buckets: string[]
  series: Series[]
}

export interface Facets {
  cameras: string[]
  classes: string[]
}

export interface LiveEvent {
  camera_id: string
  event_type: string
  class?: string
  cls?: string
  tracker_id?: string
  score?: number
  ts?: string
}

export interface Filters {
  range: string
  camera: string
  classes: string[]
  until?: string
}

export const RANGES = ['1h', '6h', '24h', '7d'] as const

/** The four classes the shipped model detects, in fixed colour-slot order. */
export const TARGET_CLASSES = ['rabbit', 'car', 'cat', 'dog'] as const

/**
 * Colour follows the entity, never its rank: a class keeps its colour when
 * filters hide others. Slots 1-4 of the validated reference palette
 * (adjacent CVD ΔE ≥ 11.8). Slots 2-4 are under 3:1 on white, so every chart
 * also carries direct labels and a table view.
 */
const CLASS_COLORS: Record<string, string> = {
  rabbit: '#257de0',
  car: '#f47230',
  cat: '#00b894',
  dog: '#f2a600',
}
const OTHER_COLOR = '#8a8a8a'

export function classColor(cls: string): string {
  return CLASS_COLORS[cls] ?? OTHER_COLOR
}

export function sortClasses(classes: string[]): string[] {
  const order = (c: string) => {
    const i = (TARGET_CLASSES as readonly string[]).indexOf(c)
    return i === -1 ? 100 : i
  }
  return [...classes].sort((a, b) => order(a) - order(b) || a.localeCompare(b))
}

export function queryString(f: Filters): string {
  const p = new URLSearchParams({ range: f.range })
  if (f.camera) p.set('camera_id', f.camera)
  if (f.classes.length) p.set('cls', f.classes.join(','))
  if (f.until) p.set('until', f.until)
  return p.toString()
}

export const fetchSummary = (f: Filters) => apiFetch<Summary>(`/api/events/summary/?${queryString(f)}`)
export const fetchTimeseries = (f: Filters) => apiFetch<Timeseries>(`/api/events/timeseries/?${queryString(f)}`)
export const fetchFacets = () => apiFetch<Facets>('/api/events/facets/')

export function formatBucket(iso: string, bucket: Window['bucket']): string {
  const d = new Date(iso)
  const hh = String(d.getUTCHours()).padStart(2, '0')
  const mm = String(d.getUTCMinutes()).padStart(2, '0')
  if (bucket === 'day') return `${d.getUTCMonth() + 1}/${d.getUTCDate()}`
  if (bucket === 'hour') return `${hh}:00`
  return `${hh}:${mm}`
}

export function formatHour(h: number): string {
  return `${String(h).padStart(2, '0')}:00–${String((h + 1) % 24).padStart(2, '0')}:00`
}

export function formatNumber(n: number): string {
  return n.toLocaleString('en-US')
}
