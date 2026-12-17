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

/** Sidebar on desktop; collapses to a scrollable top bar below 768px. */
export default function Layout() {
  return (
    <div className="flex flex-col md:flex-row h-screen">
      <aside className="md:w-56 shrink-0 bg-gray-900 text-gray-100 flex flex-col">
        <div className="p-4 text-lg font-bold border-b border-gray-700">Edge Vision</div>
        <nav aria-label="Main" className="flex md:flex-col md:flex-1 overflow-x-auto md:overflow-y-auto py-1 md:py-2">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `block shrink-0 whitespace-nowrap px-4 py-2 text-sm hover:bg-gray-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-blue-400 ${isActive ? 'bg-gray-800 text-white font-medium' : 'text-gray-300'}`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <main className="flex-1 min-w-0 overflow-y-auto p-4 md:p-6">
        <Outlet />
      </main>
    </div>
  )
}
