import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, useEffect } from 'react'
import { apiFetch } from '@/lib/api'
import { createLogger } from '@/lib/logger'

const logger = createLogger('CamerasPage')

interface Camera {
  id: number
  camera_id: string
  rtsp_uri: string
  username: string
  password: string
  width: number
  height: number
  enabled: boolean
  description: string
}

export default function CamerasPage() {
  useEffect(() => {
    logger.debug('CamerasPage mounted')
    return () => logger.debug('CamerasPage unmounted')
  }, [])

  const queryClient = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [editing, setEditing] = useState<Camera | null>(null)

  const { data: cameras = [], isLoading } = useQuery({
    queryKey: ['cameras'],
    queryFn: () => apiFetch<{ results: Camera[] }>('/api/cameras/').then(r => r.results),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiFetch(`/api/cameras/${id}/`, { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['cameras'] }),
  })

  const saveMutation = useMutation({
    mutationFn: (data: Partial<Camera>) => {
      if (editing) {
        return apiFetch(`/api/cameras/${editing.id}/`, { method: 'PUT', body: JSON.stringify(data) })
      }
      return apiFetch('/api/cameras/', { method: 'POST', body: JSON.stringify(data) })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['cameras'] })
      setShowForm(false)
      setEditing(null)
    },
  })

  if (isLoading) return <div>Loading...</div>

  return (
    <div>
      <div className="flex justify-between items-center mb-4">
        <h1 className="text-2xl font-bold">Cameras</h1>
        <button
          onClick={() => { setEditing(null); setShowForm(true) }}
          className="bg-blue-600 text-white px-4 py-2 rounded hover:bg-blue-700"
        >
          Add Camera
        </button>
      </div>

      {showForm && (
        <CameraForm
          initial={editing}
          onSave={(data) => saveMutation.mutate(data)}
          onCancel={() => { setShowForm(false); setEditing(null) }}
        />
      )}

      <div className="grid gap-4">
        {cameras.map((cam) => (
          <div key={cam.id} className="bg-white p-4 rounded shadow flex justify-between items-center">
            <div>
              <div className="font-medium">{cam.camera_id}</div>
              <div className="text-sm text-gray-500">{cam.rtsp_uri}</div>
              <div className="text-xs text-gray-400">{cam.width}x{cam.height} — {cam.description}</div>
            </div>
            <div className="flex gap-2">
              <button onClick={() => { setEditing(cam); setShowForm(true) }} className="text-blue-600 hover:underline text-sm">Edit</button>
              <button onClick={() => deleteMutation.mutate(cam.id)} className="text-red-600 hover:underline text-sm">Delete</button>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function CameraForm({ initial, onSave, onCancel }: {
  initial: Camera | null
  onSave: (data: Partial<Camera>) => void
  onCancel: () => void
}) {
  const [form, setForm] = useState({
    camera_id: initial?.camera_id || '',
    rtsp_uri: initial?.rtsp_uri || '',
    username: initial?.username || '',
    password: initial?.password || '',
    width: initial?.width || 1920,
    height: initial?.height || 1080,
    description: initial?.description || '',
    enabled: initial?.enabled ?? true,
  })

  return (
    <div className="bg-white p-4 rounded shadow mb-4">
      <div className="grid grid-cols-2 gap-4">
        <input placeholder="Camera ID" value={form.camera_id} onChange={e => setForm({ ...form, camera_id: e.target.value })} className="border p-2 rounded" />
        <input placeholder="RTSP URI" value={form.rtsp_uri} onChange={e => setForm({ ...form, rtsp_uri: e.target.value })} className="border p-2 rounded" />
        <input placeholder="Username" value={form.username} onChange={e => setForm({ ...form, username: e.target.value })} className="border p-2 rounded" />
        <input placeholder="Password" type="password" value={form.password} onChange={e => setForm({ ...form, password: e.target.value })} className="border p-2 rounded" />
        <input placeholder="Width" type="number" value={form.width} onChange={e => setForm({ ...form, width: +e.target.value })} className="border p-2 rounded" />
        <input placeholder="Height" type="number" value={form.height} onChange={e => setForm({ ...form, height: +e.target.value })} className="border p-2 rounded" />
        <input placeholder="Description" value={form.description} onChange={e => setForm({ ...form, description: e.target.value })} className="border p-2 rounded col-span-2" />
      </div>
      <div className="flex gap-2 mt-4">
        <button onClick={() => onSave(form)} className="bg-blue-600 text-white px-4 py-2 rounded">Save</button>
        <button onClick={onCancel} className="bg-gray-300 px-4 py-2 rounded">Cancel</button>
      </div>
    </div>
  )
}
