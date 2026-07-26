import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, useEffect } from 'react'
import { apiFetch } from '@/lib/api'
import { createLogger } from '@/lib/logger'

const logger = createLogger('AnalyticsPage')

interface AnalyticsProfile {
  id: number
  name: string
  config: { analytics?: Array<{ type: string; line_id?: string; zone_id?: string }> }
  applicable_model_types: string[]
}

export default function AnalyticsPage() {
  useEffect(() => {
    logger.debug('AnalyticsPage mounted')
    return () => logger.debug('AnalyticsPage unmounted')
  }, [])

  const queryClient = useQueryClient()
  const [showForm, setShowForm] = useState(false)

  const { data: profiles = [], isLoading } = useQuery({
    queryKey: ['analytics-profiles'],
    queryFn: () => apiFetch<{ results: AnalyticsProfile[] }>('/api/analytics-profiles/').then(r => r.results),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiFetch(`/api/analytics-profiles/${id}/`, { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['analytics-profiles'] }),
  })

  if (isLoading) return <div>Loading...</div>

  return (
    <div>
      <div className="flex justify-between items-center mb-4">
        <h1 className="text-2xl font-bold">Analytics Profiles</h1>
        <button onClick={() => setShowForm(!showForm)} className="bg-blue-600 text-white px-4 py-2 rounded hover:bg-blue-700">
          New Profile
        </button>
      </div>
      <p className="text-sm text-gray-500 mb-4">
        Analytics changes require container restart (cold update). Configure lines, zones, and speed estimation per camera.
      </p>

      {showForm && <ProfileForm onDone={() => { setShowForm(false); queryClient.invalidateQueries({ queryKey: ['analytics-profiles'] }) }} />}

      <div className="grid gap-4">
        {profiles.map((p) => (
          <div key={p.id} className="bg-white p-4 rounded shadow">
            <div className="flex justify-between">
              <div>
                <div className="font-medium">{p.name}</div>
                <div className="text-xs text-gray-500">
                  Types: {p.applicable_model_types.join(', ') || 'all'}
                </div>
                <div className="text-xs text-gray-400 mt-1">
                  {p.config.analytics?.length || 0} analytics rule(s):
                  {' '}{p.config.analytics?.map(a => a.type).join(', ')}
                </div>
              </div>
              <button onClick={() => deleteMutation.mutate(p.id)} className="text-red-600 hover:underline text-sm">Delete</button>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

function ProfileForm({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState('')
  const [modelTypes, setModelTypes] = useState('')
  const [configJson, setConfigJson] = useState('{"analytics": []}')

  const save = async () => {
    await apiFetch('/api/analytics-profiles/', {
      method: 'POST',
      body: JSON.stringify({
        name,
        applicable_model_types: modelTypes ? modelTypes.split(',').map(s => s.trim()) : [],
        config: JSON.parse(configJson),
      }),
    })
    onDone()
  }

  return (
    <div className="bg-white p-4 rounded shadow mb-4 space-y-3">
      <input placeholder="Profile name" value={name} onChange={e => setName(e.target.value)} className="border p-2 rounded w-full" />
      <input placeholder="Model types (comma-sep)" value={modelTypes} onChange={e => setModelTypes(e.target.value)} className="border p-2 rounded w-full" />
      <textarea placeholder='Config JSON' value={configJson} onChange={e => setConfigJson(e.target.value)} className="border p-2 rounded w-full h-32 font-mono text-sm" />
      <div className="flex gap-2">
        <button onClick={save} className="bg-blue-600 text-white px-4 py-2 rounded">Save</button>
        <button onClick={onDone} className="bg-gray-300 px-4 py-2 rounded">Cancel</button>
      </div>
    </div>
  )
}
