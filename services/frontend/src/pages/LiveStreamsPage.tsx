import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { apiFetch } from '@/lib/api'
import { createLogger } from '@/lib/logger'

const logger = createLogger('LiveStreamsPage')

interface Device {
  id: number
  device_id: string
  name: string
  online: boolean
  stream_urls: Record<string, string>
}

export default function LiveStreamsPage() {
  useEffect(() => {
    logger.debug('LiveStreamsPage mounted')
    return () => logger.debug('LiveStreamsPage unmounted')
  }, [])

  const { data: devices = [], isLoading } = useQuery({
    queryKey: ['devices'],
    queryFn: () => apiFetch<{ results: Device[] }>('/api/devices/').then(r => r.results),
    refetchInterval: 10000,
  })

  const activeStreams = devices
    .filter(d => d.online && d.stream_urls && Object.keys(d.stream_urls).length > 0)
    .flatMap(d => Object.entries(d.stream_urls).map(([camId, url]) => ({ device: d, camId, url })))

  if (isLoading) return <div>Loading...</div>

  return (
    <div>
      <h1 className="text-2xl font-bold mb-4">Live Streams</h1>
      {activeStreams.length === 0 ? (
        <div className="text-gray-500">
          No active streams. Ensure devices are online with RTSP output enabled.
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {activeStreams.map(({ device, camId, url }) => (
            <div key={`${device.device_id}-${camId}`} className="bg-black rounded overflow-hidden">
              <div className="aspect-video flex items-center justify-center text-gray-400 text-sm">
                <div className="text-center">
                  <div>RTSP: {url}</div>
                  <div className="text-xs mt-1">Connect via RTSP relay for browser playback</div>
                </div>
              </div>
              <div className="bg-gray-800 text-white text-xs p-2 flex justify-between">
                <span>{camId}</span>
                <span>{device.name}</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
