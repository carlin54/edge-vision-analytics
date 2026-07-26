import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, useCallback, useEffect } from 'react'
import { apiFetch } from '@/lib/api'
import { useWebSocket } from '@/hooks/useWebSocket'
import { createLogger } from '@/lib/logger'

const logger = createLogger('AlertsPage')

interface AlertRule {
  id: number
  name: string
  event_type: string
  condition: {
    camera_id?: string
    class?: string
    threshold_count: number
    window_seconds: number
  }
  enabled: boolean
  last_triggered: string | null
}

interface AlertTrigger {
  id: number
  alert_rule: number
  triggered_at: string
  context: { count?: number; window_seconds?: number }
}

interface AlertNotification {
  rule_name: string
  event_type: string
  triggered_at: string
  context: Record<string, unknown>
}

export default function AlertsPage() {
  useEffect(() => {
    logger.debug('AlertsPage mounted')
    return () => logger.debug('AlertsPage unmounted')
  }, [])

  const queryClient = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [expandedRule, setExpandedRule] = useState<number | null>(null)
  const [liveAlerts, setLiveAlerts] = useState<AlertNotification[]>([])

  const onMessage = useCallback((data: AlertNotification) => {
    setLiveAlerts(prev => [data, ...prev].slice(0, 50))
  }, [])

  useWebSocket<AlertNotification>('/ws/alerts/', onMessage)

  const { data: rules = [], isLoading } = useQuery({
    queryKey: ['alert-rules'],
    queryFn: () => apiFetch<{ results: AlertRule[] }>('/api/alerts/').then(r => r.results),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiFetch(`/api/alerts/${id}/`, { method: 'DELETE' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['alert-rules'] }),
  })

  const toggleMutation = useMutation({
    mutationFn: (rule: AlertRule) => apiFetch(`/api/alerts/${rule.id}/`, {
      method: 'PUT',
      body: JSON.stringify({ ...rule, enabled: !rule.enabled }),
    }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['alert-rules'] }),
  })

  if (isLoading) return <div>Loading...</div>

  return (
    <div>
      <div className="flex justify-between items-center mb-4">
        <h1 className="text-2xl font-bold">Alerts</h1>
        <button onClick={() => setShowForm(!showForm)} className="bg-blue-600 text-white px-4 py-2 rounded hover:bg-blue-700">
          New Alert Rule
        </button>
      </div>

      {showForm && <AlertForm onDone={() => { setShowForm(false); queryClient.invalidateQueries({ queryKey: ['alert-rules'] }) }} />}

      {liveAlerts.length > 0 && (
        <div className="mb-4 bg-red-50 border border-red-200 rounded p-3">
          <h3 className="text-sm font-medium text-red-800 mb-2">Live Alert Feed</h3>
          <div className="space-y-1 max-h-32 overflow-auto">
            {liveAlerts.map((a, i) => (
              <div key={i} className="text-xs text-red-700 flex justify-between">
                <span>{a.rule_name} — {a.event_type}</span>
                <span>{new Date(a.triggered_at).toLocaleTimeString()}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="space-y-3">
        {rules.map(rule => (
          <div key={rule.id} className="bg-white p-4 rounded shadow">
            <div className="flex justify-between items-start">
              <div className="cursor-pointer" onClick={() => setExpandedRule(expandedRule === rule.id ? null : rule.id)}>
                <div className="flex items-center gap-2">
                  <span className={`w-2 h-2 rounded-full ${rule.enabled ? 'bg-green-500' : 'bg-gray-400'}`} />
                  <span className="font-medium">{rule.name}</span>
                </div>
                <div className="text-xs text-gray-500 mt-1">
                  {rule.event_type} | threshold: {rule.condition.threshold_count} in {rule.condition.window_seconds}s
                  {rule.condition.camera_id && ` | camera: ${rule.condition.camera_id}`}
                  {rule.condition.class && ` | class: ${rule.condition.class}`}
                </div>
                {rule.last_triggered && (
                  <div className="text-xs text-gray-400 mt-1">Last triggered: {new Date(rule.last_triggered).toLocaleString()}</div>
                )}
              </div>
              <div className="flex gap-2">
                <button onClick={() => toggleMutation.mutate(rule)} className="text-blue-600 text-xs hover:underline">
                  {rule.enabled ? 'Disable' : 'Enable'}
                </button>
                <button onClick={() => deleteMutation.mutate(rule.id)} className="text-red-600 text-xs hover:underline">Delete</button>
              </div>
            </div>
            {expandedRule === rule.id && <TriggerHistory ruleId={rule.id} />}
          </div>
        ))}
      </div>
    </div>
  )
}

function TriggerHistory({ ruleId }: { ruleId: number }) {
  const { data: triggers = [] } = useQuery({
    queryKey: ['alert-triggers', ruleId],
    queryFn: () => apiFetch<{ results: AlertTrigger[] }>(`/api/alerts/${ruleId}/triggers/`).then(r => r.results),
  })

  return (
    <div className="mt-3 border-t pt-2">
      <h4 className="text-xs font-medium text-gray-500 mb-1">Trigger History</h4>
      {triggers.length === 0 ? (
        <div className="text-xs text-gray-400">No triggers yet.</div>
      ) : (
        <div className="space-y-1 max-h-40 overflow-auto">
          {triggers.map(t => (
            <div key={t.id} className="text-xs flex justify-between bg-gray-50 p-1 rounded">
              <span>{new Date(t.triggered_at).toLocaleString()}</span>
              <span className="text-gray-500">count: {t.context.count} in {t.context.window_seconds}s</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function AlertForm({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState('')
  const [eventType, setEventType] = useState('line_crossing')
  const [cameraId, setCameraId] = useState('')
  const [className, setClassName] = useState('')
  const [threshold, setThreshold] = useState(10)
  const [window, setWindow] = useState(300)

  const save = async () => {
    await apiFetch('/api/alerts/', {
      method: 'POST',
      body: JSON.stringify({
        name,
        event_type: eventType,
        condition: {
          ...(cameraId && { camera_id: cameraId }),
          ...(className && { class: className }),
          threshold_count: threshold,
          window_seconds: window,
        },
        enabled: true,
      }),
    })
    onDone()
  }

  return (
    <div className="bg-white p-4 rounded shadow mb-4 space-y-3">
      <input placeholder="Rule name" value={name} onChange={e => setName(e.target.value)} className="border p-2 rounded w-full" />
      <div className="grid grid-cols-2 gap-3">
        <select value={eventType} onChange={e => setEventType(e.target.value)} className="border p-2 rounded">
          <option value="line_crossing">Line Crossing</option>
          <option value="zone_enter">Zone Enter</option>
          <option value="zone_exit">Zone Exit</option>
          <option value="dwell_exceeded">Dwell Exceeded</option>
        </select>
        <input placeholder="Camera ID (optional)" value={cameraId} onChange={e => setCameraId(e.target.value)} className="border p-2 rounded" />
      </div>
      <div className="grid grid-cols-3 gap-3">
        <input placeholder="Class (optional)" value={className} onChange={e => setClassName(e.target.value)} className="border p-2 rounded" />
        <div>
          <label className="text-xs text-gray-500">Threshold count</label>
          <input type="number" value={threshold} onChange={e => setThreshold(Number(e.target.value))} className="border p-2 rounded w-full" />
        </div>
        <div>
          <label className="text-xs text-gray-500">Window (seconds)</label>
          <input type="number" value={window} onChange={e => setWindow(Number(e.target.value))} className="border p-2 rounded w-full" />
        </div>
      </div>
      <div className="flex gap-2">
        <button onClick={save} className="bg-blue-600 text-white px-4 py-2 rounded">Create Rule</button>
        <button onClick={onDone} className="bg-gray-300 px-4 py-2 rounded">Cancel</button>
      </div>
    </div>
  )
}
