import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, useCallback, useEffect } from 'react'
import { apiFetch } from '@/lib/api'
import { useWebSocket } from '@/hooks/useWebSocket'
import { createLogger } from '@/lib/logger'

const logger = createLogger('TrainingPage')

interface TrainingJob {
  id: number
  model: number
  model_name: string
  datasets: number[]
  hyperparams: { epochs: number; batch_size: number; img_size: number; lr: number; architecture: string }
  base_weights_path: string
  status: string
  progress: { epoch?: number; total_epochs?: number; loss?: number; mAP?: number; precision?: number; recall?: number; eta?: string }
  started_at: string | null
  finished_at: string | null
}

interface Model {
  id: number
  name: string
  model_type: string
  class_names: string[]
}

interface Dataset {
  id: number
  name: string
  class_names: string[]
  image_count: number
}

interface BaseModel {
  name: string
  path: string
}

interface TrainingProgress {
  epoch: number
  total_epochs: number
  loss: number
  mAP: number
  precision: number
  recall: number
  eta: string
}

export default function TrainingPage() {
  useEffect(() => {
    logger.debug('TrainingPage mounted')
    return () => logger.debug('TrainingPage unmounted')
  }, [])

  const queryClient = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [watchJobId, setWatchJobId] = useState<number | null>(null)
  const [liveProgress, setLiveProgress] = useState<Record<number, TrainingProgress>>({})

  const { data: jobs = [], isLoading } = useQuery({
    queryKey: ['training-jobs'],
    queryFn: () => apiFetch<{ results: TrainingJob[] }>('/api/training-jobs/').then(r => r.results),
    refetchInterval: 5000,
  })

  const onMessage = useCallback((data: TrainingProgress & { job_id: number }) => {
    setLiveProgress(prev => ({ ...prev, [data.job_id]: data }))
  }, [])

  useWebSocket<TrainingProgress & { job_id: number }>(
    watchJobId ? `/ws/training/${watchJobId}/` : null,
    onMessage
  )

  const cancelMutation = useMutation({
    mutationFn: (id: number) => apiFetch(`/api/training-jobs/${id}/cancel/`, { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['training-jobs'] }),
  })

  if (isLoading) return <div>Loading...</div>

  return (
    <div>
      <div className="flex justify-between items-center mb-4">
        <h1 className="text-2xl font-bold">Training Jobs</h1>
        <button onClick={() => setShowForm(!showForm)} className="bg-blue-600 text-white px-4 py-2 rounded hover:bg-blue-700">
          New Training Job
        </button>
      </div>

      {showForm && <TrainingForm onDone={() => { setShowForm(false); queryClient.invalidateQueries({ queryKey: ['training-jobs'] }) }} />}

      <div className="space-y-4">
        {jobs.map(job => {
          const progress = liveProgress[job.id] || job.progress
          return (
            <div key={job.id} className="bg-white p-4 rounded shadow">
              <div className="flex justify-between items-start">
                <div>
                  <div className="font-medium">Job #{job.id} — {job.model_name || `Model #${job.model}`}</div>
                  <div className="text-xs text-gray-500">
                    {job.hyperparams.architecture} | {job.hyperparams.epochs} epochs | batch {job.hyperparams.batch_size} | img {job.hyperparams.img_size}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className={`px-2 py-1 rounded text-xs font-medium ${
                    job.status === 'completed' ? 'bg-green-100 text-green-800' :
                    job.status === 'running' ? 'bg-blue-100 text-blue-800' :
                    job.status === 'failed' ? 'bg-red-100 text-red-800' :
                    job.status === 'cancelled' ? 'bg-gray-100 text-gray-800' :
                    'bg-yellow-100 text-yellow-800'
                  }`}>
                    {job.status}
                  </span>
                  {job.status === 'running' && (
                    <>
                      <button onClick={() => setWatchJobId(job.id)} className="text-blue-600 text-xs hover:underline">Watch</button>
                      <button onClick={() => cancelMutation.mutate(job.id)} className="text-red-600 text-xs hover:underline">Cancel</button>
                    </>
                  )}
                </div>
              </div>

              {(job.status === 'running' || job.status === 'completed') && progress && (
                <div className="mt-3">
                  <div className="flex justify-between text-xs text-gray-500 mb-1">
                    <span>Epoch {progress.epoch || 0}/{progress.total_epochs || job.hyperparams.epochs}</span>
                    {progress.eta && <span>ETA: {progress.eta}</span>}
                  </div>
                  <div className="w-full bg-gray-200 rounded h-2">
                    <div
                      className="bg-blue-600 rounded h-2 transition-all"
                      style={{ width: `${((progress.epoch || 0) / (progress.total_epochs || job.hyperparams.epochs)) * 100}%` }}
                    />
                  </div>
                  <div className="grid grid-cols-4 gap-2 mt-2 text-center text-xs">
                    <div><div className="font-bold">{progress.loss?.toFixed(4)}</div><div className="text-gray-400">Loss</div></div>
                    <div><div className="font-bold">{progress.mAP?.toFixed(3)}</div><div className="text-gray-400">mAP</div></div>
                    <div><div className="font-bold">{progress.precision?.toFixed(3)}</div><div className="text-gray-400">Precision</div></div>
                    <div><div className="font-bold">{progress.recall?.toFixed(3)}</div><div className="text-gray-400">Recall</div></div>
                  </div>
                </div>
              )}

              {job.started_at && (
                <div className="text-xs text-gray-400 mt-2">
                  Started: {new Date(job.started_at).toLocaleString()}
                  {job.finished_at && <> | Finished: {new Date(job.finished_at).toLocaleString()}</>}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

function TrainingForm({ onDone }: { onDone: () => void }) {
  const [modelId, setModelId] = useState<number | ''>('')
  const [selectedDatasets, setSelectedDatasets] = useState<number[]>([])
  const [architecture, setArchitecture] = useState('yolov8n')
  const [baseWeights, setBaseWeights] = useState('')
  const [epochs, setEpochs] = useState(100)
  const [batchSize, setBatchSize] = useState(16)
  const [imgSize, setImgSize] = useState(640)
  const [lr, setLr] = useState(0.01)

  const { data: models = [] } = useQuery({
    queryKey: ['models-list'],
    queryFn: () => apiFetch<{ results: Model[] }>('/api/models/').then(r => r.results),
  })

  const { data: datasets = [] } = useQuery({
    queryKey: ['datasets-list'],
    queryFn: () => apiFetch<{ results: Dataset[] }>('/api/datasets/').then(r => r.results),
  })

  const { data: baseModels = [] } = useQuery({
    queryKey: ['base-models'],
    queryFn: () => apiFetch<BaseModel[]>('/api/base-models/'),
  })

  const submit = async () => {
    await apiFetch('/api/training-jobs/', {
      method: 'POST',
      body: JSON.stringify({
        model: modelId,
        datasets: selectedDatasets,
        hyperparams: { architecture, epochs, batch_size: batchSize, img_size: imgSize, lr },
        base_weights_path: baseWeights,
      }),
    })
    onDone()
  }

  return (
    <div className="bg-white p-4 rounded shadow mb-4 space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="text-sm font-medium">Model</label>
          <select value={modelId} onChange={e => setModelId(e.target.value ? Number(e.target.value) : '')} className="border p-2 rounded w-full">
            <option value="">Select model...</option>
            {models.map(m => <option key={m.id} value={m.id}>{m.name} ({m.model_type})</option>)}
          </select>
        </div>
        <div>
          <label className="text-sm font-medium">Architecture</label>
          <select value={architecture} onChange={e => setArchitecture(e.target.value)} className="border p-2 rounded w-full">
            {['yolov8n', 'yolov8s', 'yolov8m', 'yolov8l', 'yolov8x'].map(a => <option key={a} value={a}>{a}</option>)}
          </select>
        </div>
      </div>

      <div>
        <label className="text-sm font-medium">Datasets (multi-select)</label>
        <div className="border rounded p-2 max-h-32 overflow-auto space-y-1">
          {datasets.map(ds => (
            <label key={ds.id} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={selectedDatasets.includes(ds.id)}
                onChange={e => {
                  if (e.target.checked) setSelectedDatasets(prev => [...prev, ds.id])
                  else setSelectedDatasets(prev => prev.filter(x => x !== ds.id))
                }}
              />
              {ds.name} ({ds.image_count} images)
            </label>
          ))}
        </div>
      </div>

      <div>
        <label className="text-sm font-medium">Base Weights</label>
        <select value={baseWeights} onChange={e => setBaseWeights(e.target.value)} className="border p-2 rounded w-full">
          <option value="">None (from scratch)</option>
          {baseModels.map(bm => <option key={bm.path} value={bm.path}>{bm.name}</option>)}
        </select>
      </div>

      <div className="grid grid-cols-4 gap-3">
        <div>
          <label className="text-xs font-medium">Epochs</label>
          <input type="number" value={epochs} onChange={e => setEpochs(Number(e.target.value))} className="border p-2 rounded w-full" />
        </div>
        <div>
          <label className="text-xs font-medium">Batch Size</label>
          <input type="number" value={batchSize} onChange={e => setBatchSize(Number(e.target.value))} className="border p-2 rounded w-full" />
        </div>
        <div>
          <label className="text-xs font-medium">Image Size</label>
          <input type="number" value={imgSize} onChange={e => setImgSize(Number(e.target.value))} className="border p-2 rounded w-full" />
        </div>
        <div>
          <label className="text-xs font-medium">Learning Rate</label>
          <input type="number" step="0.001" value={lr} onChange={e => setLr(Number(e.target.value))} className="border p-2 rounded w-full" />
        </div>
      </div>

      <div className="flex gap-2">
        <button onClick={submit} disabled={!modelId || selectedDatasets.length === 0} className="bg-blue-600 text-white px-4 py-2 rounded disabled:opacity-50">
          Start Training
        </button>
        <button onClick={onDone} className="bg-gray-300 px-4 py-2 rounded">Cancel</button>
      </div>
    </div>
  )
}
