import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, useEffect } from 'react'
import { apiFetch } from '@/lib/api'
import { createLogger } from '@/lib/logger'

const logger = createLogger('CapturesPage')

interface CaptureRoute {
  id: number
  camera: number | null
  class_filter: string
  target_dataset: number
  enabled: boolean
}

interface FrameCapture {
  id: number
  device_id: string
  camera_id: string
  timestamp: string
  full_frame_path: string
  crop_path: string
  class: string
  tracker_id: string
  confidence: number
  all_bboxes: Array<{ class: string; bbox: number[]; score: number; tracker_id: string }>
  dataset: number | null
  routed: boolean
}

interface Dataset {
  id: number
  name: string
}

export default function CapturesPage() {
  useEffect(() => {
    logger.debug('CapturesPage mounted')
    return () => logger.debug('CapturesPage unmounted')
  }, [])

  const queryClient = useQueryClient()
  const [filters, setFilters] = useState({ camera_id: '', class: '' })
  const [selected, setSelected] = useState<number[]>([])
  const [targetDataset, setTargetDataset] = useState<number | ''>('')
  const [viewCapture, setViewCapture] = useState<FrameCapture | null>(null)

  const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000'

  const queryParams = new URLSearchParams()
  if (filters.camera_id) queryParams.set('camera_id', filters.camera_id)
  if (filters.class) queryParams.set('class', filters.class)

  const { data: captures = [], isLoading } = useQuery({
    queryKey: ['captures', filters],
    queryFn: () => apiFetch<{ results: FrameCapture[] }>(`/api/captures/?${queryParams}`).then(r => r.results),
  })

  const { data: datasets = [] } = useQuery({
    queryKey: ['datasets-list'],
    queryFn: () => apiFetch<{ results: Dataset[] }>('/api/datasets/').then(r => r.results),
  })

  const addToDataset = useMutation({
    mutationFn: async () => {
      for (const captureId of selected) {
        const capture = captures.find(c => c.id === captureId)
        if (!capture || !targetDataset) continue
        await apiFetch(`/api/datasets/${targetDataset}/images/`, {
          method: 'POST',
          body: JSON.stringify({
            image_path: capture.full_frame_path,
            annotations: capture.all_bboxes.map(b => ({ bbox: b.bbox, class_id: 0 })),
            source: 'capture',
          }),
        })
      }
    },
    onSuccess: () => {
      setSelected([])
      queryClient.invalidateQueries({ queryKey: ['captures'] })
    },
  })

  const toggleSelect = (id: number) => {
    setSelected(prev => prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id])
  }

  if (isLoading) return <div>Loading...</div>

  return (
    <div>
      <div className="flex justify-between items-center mb-4">
        <h1 className="text-2xl font-bold">Captures</h1>
        {selected.length > 0 && (
          <div className="flex items-center gap-2">
            <span className="text-sm text-gray-500">{selected.length} selected</span>
            <select
              value={targetDataset}
              onChange={e => setTargetDataset(e.target.value ? Number(e.target.value) : '')}
              className="border rounded p-1 text-sm"
            >
              <option value="">Select dataset...</option>
              {datasets.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
            <button
              onClick={() => addToDataset.mutate()}
              disabled={!targetDataset}
              className="bg-blue-600 text-white px-3 py-1 rounded text-sm disabled:opacity-50"
            >
              Add to Dataset
            </button>
          </div>
        )}
      </div>

      <div className="flex gap-2 mb-4">
        <input
          placeholder="Filter camera_id"
          value={filters.camera_id}
          onChange={e => setFilters(f => ({ ...f, camera_id: e.target.value }))}
          className="border p-2 rounded text-sm"
        />
        <input
          placeholder="Filter class"
          value={filters.class}
          onChange={e => setFilters(f => ({ ...f, class: e.target.value }))}
          className="border p-2 rounded text-sm"
        />
      </div>

      <div className="grid gap-2 grid-cols-2 md:grid-cols-4 lg:grid-cols-6">
        {captures.map(cap => (
          <div
            key={cap.id}
            className={`relative cursor-pointer border-2 rounded overflow-hidden ${selected.includes(cap.id) ? 'border-blue-500' : 'border-transparent'}`}
            onClick={() => toggleSelect(cap.id)}
            onDoubleClick={() => setViewCapture(cap)}
          >
            <img src={`${apiUrl}/media/${cap.crop_path}`} alt={cap.class} className="w-full aspect-square object-cover" />
            <div className="absolute bottom-0 left-0 right-0 bg-black/60 text-white text-xs p-1">
              <div>{cap.class} ({(cap.confidence * 100).toFixed(0)}%)</div>
              <div>{cap.camera_id}</div>
            </div>
            {cap.routed && <div className="absolute top-1 right-1 bg-green-500 text-white text-xs px-1 rounded">routed</div>}
          </div>
        ))}
      </div>

      {viewCapture && (
        <div className="fixed inset-0 bg-black/80 flex items-center justify-center z-50" onClick={() => setViewCapture(null)}>
          <div className="bg-white p-4 rounded max-w-4xl max-h-[90vh] overflow-auto" onClick={e => e.stopPropagation()}>
            <img src={`${apiUrl}/media/${viewCapture.full_frame_path}`} alt="Full frame" className="w-full" />
            <div className="mt-2 text-sm">
              <div><strong>Class:</strong> {viewCapture.class} | <strong>Confidence:</strong> {(viewCapture.confidence * 100).toFixed(1)}%</div>
              <div><strong>Camera:</strong> {viewCapture.camera_id} | <strong>Device:</strong> {viewCapture.device_id}</div>
              <div><strong>Tracker:</strong> {viewCapture.tracker_id} | <strong>Time:</strong> {new Date(viewCapture.timestamp).toLocaleString()}</div>
              <div className="mt-1"><strong>All detections:</strong> {viewCapture.all_bboxes.length}</div>
            </div>
            <button onClick={() => setViewCapture(null)} className="mt-2 bg-gray-300 px-3 py-1 rounded text-sm">Close</button>
          </div>
        </div>
      )}

      <CaptureRoutingRules datasets={datasets} />
    </div>
  )
}

function CaptureRoutingRules({ datasets }: { datasets: Dataset[] }) {
  const queryClient = useQueryClient()
  const [showRoutes, setShowRoutes] = useState(false)
  const [newRoute, setNewRoute] = useState({ class_filter: '', target_dataset: '' as number | '' })

  const { data: routes = [] } = useQuery({
    queryKey: ['capture-routes'],
    queryFn: () => apiFetch<{ results: CaptureRoute[] }>('/api/capture-routes/').then(r => r.results),
    enabled: showRoutes,
  })

  const createRoute = useMutation({
    mutationFn: () => apiFetch('/api/capture-routes/', {
      method: 'POST',
      body: JSON.stringify({ class_filter: newRoute.class_filter, target_dataset: newRoute.target_dataset, enabled: true }),
    }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['capture-routes'] })
      setNewRoute({ class_filter: '', target_dataset: '' })
    },
  })

  const deleteRoute = useMutation({
    mutationFn: (id: number) => apiFetch(`/api/capture-routes/${id}/`, { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['capture-routes'] }),
  })

  return (
    <div className="mt-8 border-t pt-4">
      <button onClick={() => setShowRoutes(!showRoutes)} className="text-sm font-medium text-blue-600 hover:underline">
        {showRoutes ? '▼' : '▶'} Capture Routing Rules
      </button>
      {showRoutes && (
        <div className="mt-2 space-y-2">
          <div className="flex gap-2 items-center">
            <input placeholder="Class filter" value={newRoute.class_filter} onChange={e => setNewRoute(r => ({ ...r, class_filter: e.target.value }))} className="border p-1 rounded text-sm" />
            <select value={newRoute.target_dataset} onChange={e => setNewRoute(r => ({ ...r, target_dataset: e.target.value ? Number(e.target.value) : '' }))} className="border p-1 rounded text-sm">
              <option value="">Target dataset...</option>
              {datasets.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
            <button onClick={() => createRoute.mutate()} disabled={!newRoute.class_filter || !newRoute.target_dataset} className="bg-blue-600 text-white px-2 py-1 rounded text-sm disabled:opacity-50">Add</button>
          </div>
          {routes.map(r => (
            <div key={r.id} className="flex justify-between items-center bg-gray-50 p-2 rounded text-sm">
              <span>Class: <strong>{r.class_filter}</strong> → Dataset #{r.target_dataset} {!r.enabled && '(disabled)'}</span>
              <button onClick={() => deleteRoute.mutate(r.id)} className="text-red-600 text-xs hover:underline">Remove</button>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
