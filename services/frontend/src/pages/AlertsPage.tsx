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
  event_type?: string
  count?: number
  triggered_at: string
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
        <button onClick={() => setShowForm(!showForm)} className="bg-blue-700 text-white px-4 py-2 rounded hover:bg-blue-800"
          data-testid="alert-new">
          New alert rule
        </button>
      </div>

      {showForm && <AlertForm onDone={() => { setShowForm(false); queryClient.invalidateQueries({ queryKey: ['alert-rules'] }) }} />}

      {liveAlerts.length > 0 && (
        <div className="mb-4 bg-red-50 border border-red-200 rounded p-3">
          <h2 className="text-sm font-medium text-red-800 mb-2">Live alerts</h2>
          <div className="space-y-1 max-h-32 overflow-auto" data-testid="live-alerts">
            {liveAlerts.map((a, i) => (
              <div key={i} className="text-xs text-red-700 flex justify-between">
                <span>{a.rule_name}: {a.count} {a.event_type?.replace('_', ' ')} events</span>
                <span>{new Date(a.triggered_at).toLocaleTimeString()}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="space-y-3">
        {rules.map(rule => (
          <div key={rule.id} className="bg-white p-4 rounded shadow" data-testid="alert-rule">
            <div className="flex justify-between items-start">
              <button type="button" className="text-left" aria-expanded={expandedRule === rule.id}
                onClick={() => setExpandedRule(expandedRule === rule.id ? null : rule.id)}>
                <div className="flex items-center gap-2">
                  <span className={`w-2 h-2 rounded-full ${rule.enabled ? 'bg-green-500' : 'bg-gray-400'}`} />
                  <span className="font-medium">{rule.name}</span>
                </div>
                <div className="text-xs text-gray-600 mt-1">
                  {rule.event_type} | threshold: {rule.condition.threshold_count} in {rule.condition.window_seconds}s
                  {rule.condition.camera_id && ` | camera: ${rule.condition.camera_id}`}
                  {rule.condition.class && ` | class: ${rule.condition.class}`}
                </div>
                {rule.last_triggered && (
                  <div className="text-xs text-gray-600 mt-1">Last triggered: {new Date(rule.last_triggered).toLocaleString()}</div>
                )}
              </button>
              <div className="flex gap-2">
                <button onClick={() => toggleMutation.mutate(rule)} className="text-blue-700 text-xs hover:underline">
                  {rule.enabled ? 'Disable' : 'Enable'}
                </button>
                <button onClick={() => deleteMutation.mutate(rule.id)} className="text-red-700 text-xs hover:underline">Delete</button>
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
    // The endpoint returns a plain list (latest 100), not a paginated page.
    queryFn: () => apiFetch<AlertTrigger[]>(`/api/alerts/${ruleId}/triggers/`),
  })

  return (
    <div className="mt-3 border-t pt-2" data-testid="trigger-history">
      <h3 className="text-xs font-medium text-gray-700 mb-1">Trigger history</h3>
      {triggers.length === 0 ? (
        <div className="text-xs text-gray-600">No triggers yet.</div>
      ) : (
        <div className="space-y-1 max-h-40 overflow-auto" tabIndex={0} role="region" aria-label="Trigger history">
          {triggers.map(t => (
            <div key={t.id} className="text-xs flex justify-between bg-gray-50 p-1 rounded">
              <span>{new Date(t.triggered_at).toLocaleString()}</span>
              <span className="text-gray-600">count: {t.context.count} in {t.context.window_seconds}s</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

const EVENT_TYPES: [string, string][] = [
  ['object_entered', 'Object entered'],
  ['object_exited', 'Object exited'],
  ['line_crossing', 'Line crossing'],
]
const CLASSES = ['rabbit', 'car', 'cat', 'dog']

function AlertForm({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState('')
  const [eventType, setEventType] = useState('object_entered')
  const [cameraId, setCameraId] = useState('')
  const [className, setClassName] = useState('')
  const [threshold, setThreshold] = useState(2)
  const [window, setWindow] = useState(600)
  const [error, setError] = useState<string | null>(null)

  const save = async () => {
    if (!name.trim()) { setError('Give the rule a name.'); return }
    try {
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
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the rule.')
    }
  }

  const field = 'border border-gray-400 p-2 rounded w-full'
  const label = 'block text-xs font-medium text-gray-700 mb-1'
  return (
    <form className="bg-white p-4 rounded shadow mb-4 space-y-3" data-testid="alert-form"
      onSubmit={e => { e.preventDefault(); save() }}>
      <div>
        <label htmlFor="alert-name" className={label}>Rule name</label>
        <input id="alert-name" value={name} onChange={e => setName(e.target.value)} className={field}
          data-testid="alert-name" />
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div>
          <label htmlFor="alert-event" className={label}>When</label>
          <select id="alert-event" value={eventType} onChange={e => setEventType(e.target.value)} className={field}
            data-testid="alert-event">
            {EVENT_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="alert-class" className={label}>Class</label>
          <select id="alert-class" value={className} onChange={e => setClassName(e.target.value)} className={field}
            data-testid="alert-class">
            <option value="">Any class</option>
            {CLASSES.map(c => <option key={c} value={c}>{c}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="alert-camera" className={label}>Camera ID (blank for any)</label>
          <input id="alert-camera" value={cameraId} onChange={e => setCameraId(e.target.value)} className={field}
            data-testid="alert-camera" />
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label htmlFor="alert-threshold" className={label}>At least this many events</label>
          <input id="alert-threshold" type="number" min={1} value={threshold}
            onChange={e => setThreshold(Number(e.target.value))} className={field} data-testid="alert-threshold" />
        </div>
        <div>
          <label htmlFor="alert-window" className={label}>Within (seconds)</label>
          <input id="alert-window" type="number" min={1} value={window}
            onChange={e => setWindow(Number(e.target.value))} className={field} data-testid="alert-window" />
        </div>
      </div>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" className="bg-blue-700 text-white px-4 py-2 rounded" data-testid="alert-save">Create rule</button>
        <button type="button" onClick={onDone} className="bg-gray-200 text-gray-900 px-4 py-2 rounded">Cancel</button>
      </div>
    </form>
  )
}
