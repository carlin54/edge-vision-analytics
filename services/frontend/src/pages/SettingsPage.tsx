import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { apiFetch } from '@/lib/api'
import { createLogger } from '@/lib/logger'

const logger = createLogger('SettingsPage')

export default function SettingsPage() {
  useEffect(() => {
    logger.debug('SettingsPage mounted')
    return () => logger.debug('SettingsPage unmounted')
  }, [])

  const { data: health } = useQuery({
    queryKey: ['health'],
    queryFn: () => apiFetch<{ status: string }>('/api/health/'),
    refetchInterval: 30000,
  })

  const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000'
  const wsUrl = import.meta.env.VITE_WS_URL || 'ws://localhost:8000'
  const grafanaUrl = import.meta.env.VITE_GRAFANA_URL || 'http://localhost:3000'

  return (
    <div>
      <h1 className="text-2xl font-bold mb-4">Settings</h1>

      <div className="bg-white p-4 rounded shadow space-y-4">
        <div>
          <h2 className="font-medium mb-2">Connection Status</h2>
          <div className="flex items-center gap-2">
            <span className={`w-3 h-3 rounded-full ${health?.status === 'healthy' ? 'bg-green-500' : 'bg-red-500'}`} />
            <span>Backend: {health?.status || 'checking...'}</span>
          </div>
        </div>

        <div>
          <h2 className="font-medium mb-2">Configuration</h2>
          <table className="text-sm">
            <tbody>
              <tr><td className="pr-4 text-gray-500">API URL</td><td>{apiUrl}</td></tr>
              <tr><td className="pr-4 text-gray-500">WebSocket URL</td><td>{wsUrl}</td></tr>
              <tr><td className="pr-4 text-gray-500">Grafana URL</td><td>{grafanaUrl}</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
