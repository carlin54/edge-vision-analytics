import { Routes, Route, Navigate } from 'react-router-dom'
import Layout from './components/Layout'
import OverviewPage from './pages/OverviewPage'
import CamerasPage from './pages/CamerasPage'
import DevicesPage from './pages/DevicesPage'
import LiveStreamsPage from './pages/LiveStreamsPage'
import AnalyticsPage from './pages/AnalyticsPage'
import DashboardsPage from './pages/DashboardsPage'
import CapturesPage from './pages/CapturesPage'
import DatasetsPage from './pages/DatasetsPage'
import DatasetDetailPage from './pages/DatasetDetailPage'
import TrainingPage from './pages/TrainingPage'
import ModelsPage from './pages/ModelsPage'
import AlertsPage from './pages/AlertsPage'
import SettingsPage from './pages/SettingsPage'
import { createLogger } from '@/lib/logger'

const logger = createLogger('App')

export default function App() {
  logger.debug('App rendering')
  return (
    <Routes>
      <Route path="/" element={<Layout />}>
        <Route index element={<Navigate to="/overview" replace />} />
        <Route path="overview" element={<OverviewPage />} />
        <Route path="cameras" element={<CamerasPage />} />
        <Route path="devices" element={<DevicesPage />} />
        <Route path="streams" element={<LiveStreamsPage />} />
        <Route path="analytics" element={<AnalyticsPage />} />
        <Route path="dashboards" element={<DashboardsPage />} />
        <Route path="captures" element={<CapturesPage />} />
        <Route path="datasets" element={<DatasetsPage />} />
        <Route path="datasets/:id" element={<DatasetDetailPage />} />
        <Route path="training" element={<TrainingPage />} />
        <Route path="models" element={<ModelsPage />} />
        <Route path="alerts" element={<AlertsPage />} />
        <Route path="settings" element={<SettingsPage />} />
      </Route>
    </Routes>
  )
}
