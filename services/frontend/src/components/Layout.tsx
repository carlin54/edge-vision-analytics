import { Outlet, NavLink } from 'react-router-dom'

const navItems = [
  { to: '/overview', label: 'Overview' },
  { to: '/cameras', label: 'Cameras' },
  { to: '/devices', label: 'Devices' },
  { to: '/streams', label: 'Live Streams' },
  { to: '/analytics', label: 'Analytics' },
  { to: '/dashboards', label: 'Dashboards' },
  { to: '/captures', label: 'Captures' },
  { to: '/datasets', label: 'Datasets & Annotation' },
  { to: '/training', label: 'Training' },
  { to: '/models', label: 'Models' },
  { to: '/alerts', label: 'Alerts' },
  { to: '/settings', label: 'Settings' },
]

export default function Layout() {
  return (
    <div className="flex h-screen">
      <aside className="w-56 bg-gray-900 text-gray-100 flex flex-col">
        <div className="p-4 text-lg font-bold border-b border-gray-700">
          Edge Vision
        </div>
        <nav className="flex-1 overflow-y-auto py-2">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `block px-4 py-2 text-sm hover:bg-gray-800 ${isActive ? 'bg-gray-800 text-white font-medium' : 'text-gray-300'}`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <main className="flex-1 overflow-y-auto p-6">
        <Outlet />
      </main>
    </div>
  )
}
