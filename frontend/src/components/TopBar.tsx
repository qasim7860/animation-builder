import { Link, NavLink } from 'react-router-dom'
import { Settings } from 'lucide-react'
import { useActiveJobs, useLive } from '../store'

export default function TopBar() {
  const { system, connected } = useLive()
  const active = useActiveJobs()
  const busy = active.some((j) => j.status === 'running')
  const vram = system?.gpu.vram_total_gb ? `${Math.round(system.gpu.vram_total_gb)} GB` : ''
  let dot = '#22C55E'
  let label = `GPU ready${vram ? ' · ' + vram : ''}`
  if (!connected) { dot = '#9A96AC'; label = 'Connecting…' }
  else if (system && !system.gpu.available) { dot = '#9A96AC'; label = 'No NVIDIA GPU found' }
  else if (busy) { dot = '#6A45F5'; label = `GPU busy${vram ? ' · ' + vram : ''}` }

  return (
    <header className="topbar">
      <Link to="/" className="brand" aria-label="Animation Builder home">
        <span className="brand-mark" aria-hidden="true">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="#fff"><path d="M7 4.5v15l12.5-7.5z" /></svg>
        </span>
        <span className="brand-name">Animation Builder</span>
      </Link>
      <nav className="nav" aria-label="Main">
        <NavLink to="/" end className={({ isActive }) => `nav-pill${isActive || location.pathname.startsWith('/render') ? ' active' : ''}`}>Create</NavLink>
        <NavLink to="/library" className={({ isActive }) => `nav-pill${isActive ? ' active' : ''}`}>Library</NavLink>
        <NavLink to="/health" className={({ isActive }) => `nav-pill${isActive ? ' active' : ''}`}>Laptop health</NavLink>
      </nav>
      <div className="topbar-right">
        <Link to="/health" className="status-pill"><span className="dot" style={{ background: dot }} />{label}</Link>
        <Link to="/health#details" className="icon-btn" aria-label="System details"><Settings size={18} /></Link>
      </div>
    </header>
  )
}
