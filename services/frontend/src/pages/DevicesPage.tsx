import { useQuery } from '@tanstack/react-query'
import { useState, useCallback, useEffect } from 'react'
import { apiFetch } from '@/lib/api'
import { useWebSocket } from '@/hooks/useWebSocket'
import { createLogger } from '@/lib/logger'

const logger = createLogger('DevicesPage')

interface Device {
  id: number
  device_id: string
  name: string
  model_type: string
  max_streams: number
  online: boolean
  status: string
  gpu_name: string
  gpu_memory_mb: number
  cuda_version: string
}

interface Heartbeat {
  device_id: string
  status: string
  fps: number
  gpu_util: number
  cpu_util: number
  mem_used_mb: number
  cameras: Array<{ camera_id: string; fps: number; status: string }>
}

export default function DevicesPage() {
  useEffect(() => {
    logger.debug('DevicesPage mounted')
    return () => logger.debug('DevicesPage unmounted')
  }, [])

  const [telemetry, setTelemetry] = useState<Record<string, Heartbeat>>({})

  const { data: devices = [], isLoading } = useQuery({
    queryKey: ['devices'],
    queryFn: () => apiFetch<{ results: Device[] }>('/api/devices/').then(r => r.results),
    refetchInterval: 10000,
  })

  const onMessage = useCallback((data: Heartbeat) => {
    setTelemetry(prev => ({ ...prev, [data.device_id]: data }))
  }, [])

  useWebSocket<Heartbeat>('/ws/devices/', onMessage)

  if (isLoading) return <div>Loading...</div>

  return (
    <div>
      <h1 className="text-2xl font-bold mb-4">Devices</h1>
      <div className="grid gap-4 md:grid-cols-2">
        {devices.map((device) => {
          const t = telemetry[device.device_id]
          return (
            <div key={device.id} className="bg-white p-4 rounded shadow">
              <div className="flex justify-between items-start">
                <div>
                  <div className="font-medium text-lg">{device.name}</div>
                  <div className="text-sm text-gray-500">{device.model_type} — max {device.max_streams} streams</div>
                </div>
                <span className={`px-2 py-1 rounded text-xs font-medium ${device.online ? 'bg-green-100 text-green-800' : 'bg-red-100 text-red-800'}`}>
                  {device.online ? (t?.status || device.status) : 'offline'}
                </span>
              </div>
              {device.gpu_name && (
                <div className="mt-2 text-xs text-gray-400">
                  {device.gpu_name} ({device.gpu_memory_mb}MB) — CUDA {device.cuda_version}
                </div>
              )}
              {t && (
                <div className="mt-3 grid grid-cols-4 gap-2 text-center">
                  <div><div className="text-lg font-bold">{t.fps?.toFixed(1)}</div><div className="text-xs text-gray-500">FPS</div></div>
                  <div><div className="text-lg font-bold">{t.gpu_util}%</div><div className="text-xs text-gray-500">GPU</div></div>
                  <div><div className="text-lg font-bold">{t.cpu_util}%</div><div className="text-xs text-gray-500">CPU</div></div>
                  <div><div className="text-lg font-bold">{t.mem_used_mb}</div><div className="text-xs text-gray-500">MB</div></div>
                </div>
              )}
              {t?.cameras && (
                <div className="mt-2 border-t pt-2">
                  {t.cameras.map((cam) => (
                    <div key={cam.camera_id} className="flex justify-between text-xs text-gray-600">
                      <span>{cam.camera_id}</span>
                      <span>{cam.fps?.toFixed(1)} fps — {cam.status}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
