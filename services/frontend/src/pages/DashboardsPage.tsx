import { useEffect } from 'react'
import { createLogger } from '@/lib/logger'

const logger = createLogger('DashboardsPage')

export default function DashboardsPage() {
  useEffect(() => {
    logger.debug('DashboardsPage mounted')
    return () => logger.debug('DashboardsPage unmounted')
  }, [])

  const grafanaUrl = import.meta.env.VITE_GRAFANA_URL || 'http://localhost:3000'

  return (
    <div className="h-full flex flex-col">
      <h1 className="text-2xl font-bold mb-4">Dashboards</h1>
      <div className="flex-1 min-h-0">
        <iframe
          src={`${grafanaUrl}/d/system-overview?orgId=1&kiosk`}
          className="w-full h-full border rounded"
          title="Grafana Dashboard"
        />
      </div>
    </div>
  )
}
