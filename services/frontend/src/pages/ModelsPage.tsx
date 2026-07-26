import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, useEffect } from 'react'
import { apiFetch } from '@/lib/api'
import { createLogger } from '@/lib/logger'

const logger = createLogger('ModelsPage')

interface ModelRecord {
  id: number
  name: string
  model_type: string
  architecture: string
  class_names: string[]
  active_version: number | null
}

interface ModelVersion {
  id: number
  version: number
  onnx_path: string
  input_dims: number[]
  num_classes: number
  metrics: { mAP?: number; precision?: number; recall?: number; loss?: number } | null
  status: string
  created_at: string
}

interface EngineFile {
  id: number
  gpu_name: string
  model_version: number
  file_size_bytes: number
  device_id: string
  created_at: string
}

interface BaseModel {
  name: string
  path: string
}

export default function ModelsPage() {
  useEffect(() => {
    logger.debug('ModelsPage mounted')
    return () => logger.debug('ModelsPage unmounted')
  }, [])

  const queryClient = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [expandedModel, setExpandedModel] = useState<number | null>(null)
  const [showEngines, setShowEngines] = useState(false)

  const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000'

  const { data: models = [], isLoading } = useQuery({
    queryKey: ['models'],
    queryFn: () => apiFetch<{ results: ModelRecord[] }>('/api/models/').then(r => r.results),
  })

  const { data: engines = [] } = useQuery({
    queryKey: ['engines'],
    queryFn: () => apiFetch<{ results: EngineFile[] }>('/api/engines/').then(r => r.results),
    enabled: showEngines,
  })

  const { data: baseModels = [] } = useQuery({
    queryKey: ['base-models'],
    queryFn: () => apiFetch<BaseModel[]>('/api/base-models/'),
  })

  if (isLoading) return <div>Loading...</div>

  return (
    <div>
      <div className="flex justify-between items-center mb-4">
        <h1 className="text-2xl font-bold">Models</h1>
        <div className="flex gap-2">
          <button onClick={() => setShowEngines(!showEngines)} className="bg-gray-200 px-3 py-2 rounded text-sm">
            {showEngines ? 'Hide' : 'Show'} Engine Cache
          </button>
          <button onClick={() => setShowForm(!showForm)} className="bg-blue-600 text-white px-4 py-2 rounded hover:bg-blue-700">
            New Model
          </button>
        </div>
      </div>

      {showForm && <ModelForm onDone={() => { setShowForm(false); queryClient.invalidateQueries({ queryKey: ['models'] }) }} />}

      {showEngines && (
        <div className="bg-gray-50 p-4 rounded mb-4">
          <h2 className="font-medium mb-2">Engine Cache ({engines.length} files)</h2>
          <div className="space-y-1 max-h-48 overflow-auto">
            {engines.map(e => (
              <div key={e.id} className="flex justify-between text-xs bg-white p-2 rounded">
                <span>{e.gpu_name} — v{e.model_version}</span>
                <span>{(e.file_size_bytes / 1048576).toFixed(1)} MB — built by {e.device_id}</span>
              </div>
            ))}
            {engines.length === 0 && <div className="text-xs text-gray-400">No cached engines yet.</div>}
          </div>
        </div>
      )}

      {baseModels.length > 0 && (
        <div className="bg-blue-50 p-3 rounded mb-4">
          <h3 className="text-sm font-medium mb-1">Base Models Available</h3>
          <div className="flex flex-wrap gap-2">
            {baseModels.map(bm => (
              <span key={bm.path} className="text-xs bg-white px-2 py-1 rounded border">{bm.name}</span>
            ))}
          </div>
        </div>
      )}

      <div className="space-y-4">
        {models.map(model => (
          <div key={model.id} className="bg-white p-4 rounded shadow">
            <div className="flex justify-between items-start cursor-pointer" onClick={() => setExpandedModel(expandedModel === model.id ? null : model.id)}>
              <div>
                <div className="font-medium text-lg">{model.name}</div>
                <div className="text-sm text-gray-500">
                  {model.model_type} | {model.architecture} | {model.class_names.join(', ')}
                </div>
                <div className="text-xs text-gray-400">
                  Active version: {model.active_version ?? 'none'}
                </div>
              </div>
              <span className="text-gray-400">{expandedModel === model.id ? '▼' : '▶'}</span>
            </div>

            {expandedModel === model.id && <ModelVersions modelId={model.id} apiUrl={apiUrl} />}
          </div>
        ))}
      </div>
    </div>
  )
}

function ModelVersions({ modelId, apiUrl }: { modelId: number; apiUrl: string }) {
  const queryClient = useQueryClient()

  const { data: versions = [] } = useQuery({
    queryKey: ['model-versions', modelId],
    queryFn: () => apiFetch<{ results: ModelVersion[] }>(`/api/models/${modelId}/versions/`).then(r => r.results),
  })

  const deployMutation = useMutation({
    mutationFn: (versionId: number) => apiFetch(`/api/models/${modelId}/`, {
      method: 'PUT',
      body: JSON.stringify({ active_version: versionId }),
    }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['models'] })
      queryClient.invalidateQueries({ queryKey: ['model-versions', modelId] })
    },
  })

  const importBaseMutation = useMutation({
    mutationFn: (basePath: string) => apiFetch(`/api/models/${modelId}/import-base/`, {
      method: 'POST',
      body: JSON.stringify({ base_model_path: basePath }),
    }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['model-versions', modelId] }),
  })

  const { data: baseModels = [] } = useQuery({
    queryKey: ['base-models'],
    queryFn: () => apiFetch<{ name: string; path: string }[]>('/api/base-models/'),
  })

  return (
    <div className="mt-3 border-t pt-3 space-y-2">
      <div className="flex justify-between items-center">
        <h4 className="text-sm font-medium">Versions ({versions.length})</h4>
        {baseModels.length > 0 && (
          <select onChange={e => { if (e.target.value) importBaseMutation.mutate(e.target.value); e.target.value = '' }} className="text-xs border rounded p-1">
            <option value="">Import base model...</option>
            {baseModels.map(bm => <option key={bm.path} value={bm.path}>{bm.name}</option>)}
          </select>
        )}
      </div>
      {versions.map(v => (
        <div key={v.id} className="flex justify-between items-center bg-gray-50 p-2 rounded text-sm">
          <div>
            <span className="font-medium">v{v.version}</span>
            <span className="text-gray-400 ml-2">{new Date(v.created_at).toLocaleDateString()}</span>
            {v.metrics && (
              <span className="text-xs text-gray-500 ml-2">
                mAP: {v.metrics.mAP?.toFixed(3)} | P: {v.metrics.precision?.toFixed(3)} | R: {v.metrics.recall?.toFixed(3)}
              </span>
            )}
          </div>
          <div className="flex gap-2">
            <a href={`${apiUrl}/api/models/${modelId}/versions/${v.version}/download/`} className="text-blue-600 text-xs hover:underline">ONNX</a>
            <button onClick={() => deployMutation.mutate(v.id)} className="text-green-600 text-xs hover:underline">Deploy</button>
          </div>
        </div>
      ))}
      {versions.length === 0 && <div className="text-xs text-gray-400">No versions yet. Train or import a base model.</div>}
    </div>
  )
}

function ModelForm({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState('')
  const [modelType, setModelType] = useState('vehicle-det')
  const [architecture, setArchitecture] = useState('yolov8n')
  const [classNames, setClassNames] = useState('')

  const save = async () => {
    await apiFetch('/api/models/', {
      method: 'POST',
      body: JSON.stringify({
        name,
        model_type: modelType,
        architecture,
        class_names: classNames.split(',').map(s => s.trim()).filter(Boolean),
      }),
    })
    onDone()
  }

  return (
    <div className="bg-white p-4 rounded shadow mb-4 space-y-3">
      <input placeholder="Model name" value={name} onChange={e => setName(e.target.value)} className="border p-2 rounded w-full" />
      <div className="grid grid-cols-2 gap-3">
        <select value={modelType} onChange={e => setModelType(e.target.value)} className="border p-2 rounded">
          <option value="vehicle-det">Vehicle Detection</option>
          <option value="people-det">People Detection</option>
          <option value="general-det">General Detection</option>
        </select>
        <select value={architecture} onChange={e => setArchitecture(e.target.value)} className="border p-2 rounded">
          {['yolov8n', 'yolov8s', 'yolov8m', 'yolov8l', 'yolov8x'].map(a => <option key={a} value={a}>{a}</option>)}
        </select>
      </div>
      <input placeholder="Class names (comma-sep, e.g. car,truck,bus,motorcycle,bicycle)" value={classNames} onChange={e => setClassNames(e.target.value)} className="border p-2 rounded w-full" />
      <div className="flex gap-2">
        <button onClick={save} className="bg-blue-600 text-white px-4 py-2 rounded">Create</button>
        <button onClick={onDone} className="bg-gray-300 px-4 py-2 rounded">Cancel</button>
      </div>
    </div>
  )
}
