import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { apiFetch } from '@/lib/api'
import { createLogger } from '@/lib/logger'

const logger = createLogger('DatasetsPage')

interface Dataset {
  id: number
  name: string
  class_names: string[]
  description: string
  image_count: number
}

export default function DatasetsPage() {
  useEffect(() => {
    logger.debug('DatasetsPage mounted')
    return () => logger.debug('DatasetsPage unmounted')
  }, [])

  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const [showForm, setShowForm] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState<number | null>(null)
  const [mergeTargets, setMergeTargets] = useState<number[]>([])

  const { data: datasets = [], isLoading } = useQuery({
    queryKey: ['datasets'],
    queryFn: () => apiFetch<{ results: Dataset[] }>('/api/datasets/').then(r => r.results),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiFetch(`/api/datasets/${id}/`, { method: 'DELETE' }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['datasets'] })
      setConfirmDelete(null)
    },
  })

  const dedupMutation = useMutation({
    mutationFn: (id: number) => apiFetch(`/api/datasets/${id}/dedup/`, { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['datasets'] }),
  })

  const mergeMutation = useMutation({
    mutationFn: async () => {
      if (mergeTargets.length < 2) return
      await apiFetch(`/api/datasets/${mergeTargets[0]}/merge/`, {
        method: 'POST',
        body: JSON.stringify({ source_dataset_ids: mergeTargets.slice(1) }),
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['datasets'] })
      setMergeTargets([])
    },
  })

  if (isLoading) return <div>Loading...</div>

  return (
    <div>
      <div className="flex justify-between items-center mb-4">
        <h1 className="text-2xl font-bold">Datasets</h1>
        <div className="flex gap-2">
          {mergeTargets.length >= 2 && (
            <button onClick={() => mergeMutation.mutate()} className="bg-purple-600 text-white px-4 py-2 rounded text-sm">
              Merge {mergeTargets.length} Datasets
            </button>
          )}
          <button onClick={() => setShowForm(!showForm)} className="bg-blue-600 text-white px-4 py-2 rounded hover:bg-blue-700">
            New Dataset
          </button>
        </div>
      </div>

      {showForm && <DatasetForm onDone={() => { setShowForm(false); queryClient.invalidateQueries({ queryKey: ['datasets'] }) }} />}

      <div className="grid gap-4">
        {datasets.map(ds => (
          <div key={ds.id} className="bg-white p-4 rounded shadow">
            <div className="flex justify-between items-start">
              <div className="flex-1">
                <div className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={mergeTargets.includes(ds.id)}
                    onChange={e => {
                      if (e.target.checked) setMergeTargets(prev => [...prev, ds.id])
                      else setMergeTargets(prev => prev.filter(x => x !== ds.id))
                    }}
                    className="mr-1"
                  />
                  <span className="font-medium text-lg cursor-pointer hover:text-blue-600" onClick={() => navigate(`/datasets/${ds.id}`)}>
                    {ds.name}
                  </span>
                </div>
                <div className="text-sm text-gray-500 mt-1">
                  Classes: {ds.class_names.join(', ')} | Images: {ds.image_count}
                </div>
                {ds.description && <div className="text-xs text-gray-400 mt-1">{ds.description}</div>}
              </div>
              <div className="flex gap-2">
                <button onClick={() => dedupMutation.mutate(ds.id)} className="text-blue-600 hover:underline text-sm">Dedup</button>
                <button onClick={() => setConfirmDelete(ds.id)} className="text-red-600 hover:underline text-sm">Delete</button>
              </div>
            </div>
          </div>
        ))}
      </div>

      {confirmDelete && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white p-6 rounded shadow-lg max-w-sm">
            <h3 className="font-bold text-lg mb-2">Confirm Delete</h3>
            <p className="text-sm text-gray-600 mb-4">This will permanently delete the dataset and all its images. This cannot be undone.</p>
            <div className="flex gap-2 justify-end">
              <button onClick={() => setConfirmDelete(null)} className="bg-gray-300 px-4 py-2 rounded">Cancel</button>
              <button onClick={() => deleteMutation.mutate(confirmDelete)} className="bg-red-600 text-white px-4 py-2 rounded">Delete</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function DatasetForm({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState('')
  const [classNames, setClassNames] = useState('')
  const [description, setDescription] = useState('')

  const save = async () => {
    await apiFetch('/api/datasets/', {
      method: 'POST',
      body: JSON.stringify({
        name,
        class_names: classNames.split(',').map(s => s.trim()).filter(Boolean),
        description,
      }),
    })
    onDone()
  }

  return (
    <div className="bg-white p-4 rounded shadow mb-4 space-y-3">
      <input placeholder="Dataset name" value={name} onChange={e => setName(e.target.value)} className="border p-2 rounded w-full" />
      <input placeholder="Class names (comma-sep, e.g. car,truck,bus)" value={classNames} onChange={e => setClassNames(e.target.value)} className="border p-2 rounded w-full" />
      <input placeholder="Description (optional)" value={description} onChange={e => setDescription(e.target.value)} className="border p-2 rounded w-full" />
      <div className="flex gap-2">
        <button onClick={save} className="bg-blue-600 text-white px-4 py-2 rounded">Create</button>
        <button onClick={onDone} className="bg-gray-300 px-4 py-2 rounded">Cancel</button>
      </div>
    </div>
  )
}
