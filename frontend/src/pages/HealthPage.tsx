import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, AudioLines, Check, ChevronRight, Clock, Cpu, Sparkles, Wrench } from 'lucide-react'
import { api, formatDuration, type Asset, type GpuSample } from '../api'
import { useLive } from '../store'
import { Ring, Sparks } from '../components/Bits'

const WINDOW = 120 // samples (2 minutes at 1/s)

export default function HealthPage() {
  const { gpu, history, system } = useLive()
  const [tab, setTab] = useState<'memory' | 'heat'>('memory')
  const [paused, setPaused] = useState(false)
  const [frozen, setFrozen] = useState<GpuSample[] | null>(null)
  const [showDetails, setShowDetails] = useState(location.hash === '#details')
  const [showDriverHelp, setShowDriverHelp] = useState(false)
  const [jobs, setJobs] = useState<Asset[]>([])

  useEffect(() => {
    Promise.all([api.assets('', 'all', 5), api.failed(3)])
      .then(([ok, bad]) => setJobs([...ok.items, ...bad].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 5)))
      .catch(() => undefined)
  }, [])

  const samples = (paused && frozen) ? frozen : history.slice(-WINDOW)
  const last = gpu ?? samples[samples.length - 1]
  const busy = !!last?.stage
  const vramTotal = last?.vram_total || system?.gpu.vram_total_gb || 8
  const ramTotal = last?.ram_total || system?.gpu.ram_total_gb || 16

  const subline = !last ? 'Reading your GPU…'
    : last.stage === 'sound' ? 'Adding sound to your video. Everything looks normal.'
    : busy ? 'Working hard on your video. Everything looks normal.'
    : 'Resting. Ready for your next video.'

  const mem = tab === 'memory'
  const max = mem ? Math.max(16, Math.ceil(ramTotal / 4) * 4) : 100
  const limit = mem ? vramTotal : 87
  const chart = useMemo(() => {
    const n = samples.length
    if (n < 2) return { a: '', b: '', bands: [] as { left: number; width: number; kind: string }[] }
    const x = (i: number) => ((i / (n - 1)) * 1000).toFixed(1)
    const y = (v: number) => (220 - (Math.min(max, v) / max) * 220).toFixed(1)
    const a = samples.map((s, i) => `${x(i)},${y(mem ? s.vram : s.util)}`).join(' ')
    const b = samples.map((s, i) => `${x(i)},${y(mem ? s.ram : s.temp)}`).join(' ')
    const bands: { left: number; width: number; kind: string }[] = []
    let start = -1
    let kind: string | null = null
    const kindOf = (st: string | null) => (st === 'sound' ? 'sound' : st && st !== 'queued' && st !== 'save' ? 'video' : null)
    for (let i = 0; i <= n; i++) {
      const k = i < n ? kindOf(samples[i].stage) : null
      if (k !== kind) {
        if (kind) bands.push({ left: (start / (n - 1)) * 100, width: ((i - 1 - start) / (n - 1)) * 100, kind })
        kind = k
        start = i
      }
    }
    return { a, b, bands }
  }, [samples, mem, max])

  const ticks = [1, 0.75, 0.5, 0.25, 0].map((f) => (mem ? `${Math.round(max * f)} GB` : `${Math.round(max * f)}`))
  const temp = last?.temp ?? 0
  const util = last?.util ?? 0
  const vram = last?.vram ?? 0
  const ram = last?.ram ?? 0
  const ramLabel = system?.in_docker ? 'Docker memory' : 'System RAM'

  return (
    <div className="stack" style={{ gap: 18 }}>
      <div className="spread" style={{ alignItems: 'flex-end' }}>
        <div className="page-head">
          <h1 className="h1">Laptop health<Sparks /></h1>
          <p className="sub">{subline}</p>
        </div>
        <div className="row">
          <span className="small muted row" style={{ gap: 8 }}><span className="dot" style={{ background: paused ? '#9A96AC' : '#22C55E' }} />{paused ? 'Paused' : 'Live · 1 reading per second'}</span>
          <button type="button" className="btn" style={{ borderRadius: 999 }} aria-pressed={paused}
            onClick={() => { setFrozen(paused ? null : history.slice(-WINDOW)); setPaused(!paused) }}>{paused ? 'Resume' : 'Pause'}</button>
        </div>
      </div>

      {system && !system.driver_ok && (
        <div className="banner banner-yellow" role="status">
          <span className="text"><Wrench size={20} color="#6A45F5" /> Update your NVIDIA driver ({system.gpu.driver.split('.')[0]} to {system.required_driver}+) for the newest video models</span>
          <button type="button" className="btn" onClick={() => setShowDriverHelp(!showDriverHelp)}>{showDriverHelp ? 'Hide' : 'Show me how'}</button>
          {showDriverHelp && (
            <ol className="small" style={{ flexBasis: '100%', margin: 0, paddingLeft: 20, fontWeight: 500 }}>
              <li>Open the <b>NVIDIA app</b> from the Start menu (or download it from nvidia.com).</li>
              <li>Go to <b>Drivers</b> and choose <b>NVIDIA Studio Driver</b>.</li>
              <li>Click <b>Download</b>, then <b>Express installation</b>, and restart when it asks.</li>
            </ol>
          )}
        </div>
      )}
      {system && system.gpu.available === false && (
        <div className="banner banner-red" role="alert"><span className="text"><AlertTriangle size={20} /> No NVIDIA GPU was found. Video generation needs one.</span></div>
      )}

      <div className="gauges">
        <Gauge title="Video memory" color="#6A45F5" frac={vram / vramTotal} center={`${vram.toFixed(1)} /\n${Math.round(vramTotal)} GB`} size={15}
          note={vram / vramTotal > 0.85 ? 'Nearly full, normal while rendering' : vram / vramTotal > 0.3 ? 'In use' : 'Lots of room'} />
        <Gauge title="GPU effort" color="#6A45F5" frac={util / 100} center={`${util}%`} size={19} note={util > 90 ? 'Going all out' : util > 40 ? 'Busy' : 'Resting'} />
        <Gauge title="Temperature" color="#FF6B57" frac={temp / 100} center={`${temp}°C`} size={18} note={temp >= 87 ? 'Hot. Check the fans and vents' : 'Fine below 87°C'} />
        <Gauge title={ramLabel} color="#A3D911" frac={ram / ramTotal} center={`${ram.toFixed(1)} /\n${Math.round(ramTotal)} GB`} size={15}
          note={ram / ramTotal > 0.8 ? (busy ? 'Model is borrowing RAM' : 'Busy') : 'Plenty free'} />
      </div>

      <div className="card stack" style={{ gap: 14, padding: '18px 20px 14px' }}>
        <div className="spread">
          <h2 className="h2" style={{ fontSize: 22 }}>Last 2 minutes</h2>
          <div className="seg soft solid" role="group" aria-label="Chart">
            <button type="button" className={mem ? 'on' : ''} aria-pressed={mem} onClick={() => setTab('memory')}>Memory</button>
            <button type="button" className={!mem ? 'on' : ''} aria-pressed={!mem} onClick={() => setTab('heat')}>Heat &amp; effort</button>
          </div>
        </div>
        <div className="row" style={{ gap: 10, flexWrap: 'nowrap', alignItems: 'stretch' }}>
          <div className="yaxis" aria-hidden="true">{ticks.map((t) => <span key={t}>{t}</span>)}</div>
          <div className="chart">
            {[0, 25, 50, 75, 100].map((p) => <span key={p} className="grid-line" style={{ top: `${p}%` }} />)}
            {chart.bands.map((b, i) => (
              <div key={i} className="band" style={{ left: `${b.left}%`, width: `${b.width}%`, background: b.kind === 'video' ? 'rgba(106,69,245,0.07)' : 'rgba(163,217,17,0.14)' }}>
                {b.width > 13 && <span className="band-label">{b.kind === 'video' ? <><Sparkles size={13} /> Making video</> : <><AudioLines size={13} /> Adding sound</>}</span>}
              </div>
            ))}
            <svg viewBox="0 0 1000 220" preserveAspectRatio="none" role="img"
              aria-label={mem ? `Video memory ${vram.toFixed(1)} of ${Math.round(vramTotal)} GB, ${ramLabel} ${ram.toFixed(1)} of ${Math.round(ramTotal)} GB` : `GPU effort ${util} percent, temperature ${temp} degrees`}>
              <line x1="0" x2="1000" y1={220 - (limit / max) * 220} y2={220 - (limit / max) * 220} stroke="#9A96AC" strokeWidth="1.5" strokeDasharray="6 6" vectorEffect="non-scaling-stroke" />
              {chart.a && <polygon points={`0,220 ${chart.a} 1000,220`} fill="rgba(106,69,245,0.10)" />}
              {chart.b && <polyline points={chart.b} fill="none" stroke="#FF6B57" strokeWidth="2.5" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />}
              {chart.a && <polyline points={chart.a} fill="none" stroke="#6A45F5" strokeWidth="3" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />}
            </svg>
            <span className="limit" style={{ top: `${(1 - limit / max) * 100}%` }}>{mem ? `${Math.round(vramTotal)} GB VRAM limit` : '87°C warning'}</span>
          </div>
        </div>
        <div className="tiny muted" style={{ display: 'flex', justifyContent: 'space-between', paddingLeft: 54 }} aria-hidden="true">
          <span>2:00</span><span>1:30</span><span>1:00</span><span>0:30</span><span>now</span>
        </div>
        <div className="legend">
          <span><i style={{ background: '#6A45F5' }} />{mem ? 'Video memory' : 'GPU effort %'}</span>
          <span><i style={{ background: '#FF6B57' }} />{mem ? ramLabel : 'Temperature °C'}</span>
        </div>
      </div>

      <div className="card stack" style={{ gap: 6, padding: '18px 20px' }}>
        <h2 className="h2" style={{ fontSize: 22, marginBottom: 6 }}>Recent jobs</h2>
        {jobs.length === 0 && <p className="muted small" style={{ margin: 0 }}>Peak memory and timings show up here after your first render.</p>}
        {jobs.map((j) => {
          const ok = j.status === 'done'
          return (
            <div key={j.id} className="job-row">
              <span className="mini">{j.main?.thumb_url && <img src={j.main.thumb_url} alt="" />}</span>
              <span className="name">{j.title}</span>
              <span className="stat"><Clock size={15} />{formatDuration(j.render_seconds)}</span>
              <span className="stat"><Cpu size={15} />{j.peak_vram ? `${j.peak_vram.toFixed(1)} GB` : '—'}</span>
              <span className={`tag ${ok ? 'tag-green' : 'tag-coral'}`} style={{ minWidth: 190 }} title={j.error ?? undefined}>
                {ok ? <Check size={14} /> : <AlertTriangle size={14} />}
                {ok ? (j.has_audio ? 'Done + sound' : 'Done · silent') : (j.error?.includes('memory') ? 'Out of memory' : 'Failed')}
              </span>
            </div>
          )
        })}
        <button type="button" className="btn btn-ghost" id="details" style={{ alignSelf: 'flex-start', padding: 0, color: '#5232E0' }} aria-expanded={showDetails} onClick={() => setShowDetails(!showDetails)}>
          {showDetails ? 'Hide technical details' : 'Show technical details'} <ChevronRight size={14} style={{ transform: showDetails ? 'rotate(90deg)' : undefined }} />
        </button>
        {showDetails && system && (
          <dl className="details">
            <div><dt>GPU</dt><dd>{system.gpu.name}</dd></div>
            <div><dt>Driver · CUDA</dt><dd>{system.gpu.driver || '—'}{system.gpu.cuda ? ` · CUDA ${system.gpu.cuda}` : ''}</dd></div>
            <div><dt>Power draw</dt><dd>{last?.power != null ? `${last.power} W` : 'Not reported by this laptop'}</dd></div>
            <div><dt>Throttling</dt><dd>{last?.throttle === 'power' ? 'Power cap (normal under load)' : last?.throttle === 'thermal' ? 'Thermal: too hot' : last?.throttle === 'hardware' ? 'Hardware slowdown' : 'None'}</dd></div>
            <div><dt>Power source</dt><dd>{last?.plugged == null ? 'Unknown' : last.plugged ? 'Plugged in' : 'On battery: the GPU runs slower'}</dd></div>
            <div><dt>Engine</dt><dd>{system.engine.mode === 'fake' ? 'Demo engine' : `ComfyUI · ${system.engine.running ? 'running' : system.engine.installed ? 'stopped' : 'not installed'}`}</dd></div>
            {system.in_docker && <div><dt>Docker memory</dt><dd>{Math.round(ramTotal)} GB of your laptop's RAM. Raise it with .wslconfig (see README).</dd></div>}
            <div><dt>Library folder</dt><dd>{system.library_dir}</dd></div>
            <div><dt>Free disk space</dt><dd>{system.disk_free_gb} GB</dd></div>
          </dl>
        )}
      </div>
    </div>
  )
}

function Gauge({ title, note, color, frac, center, size }: { title: string; note: string; color: string; frac: number; center: string; size: number }) {
  return (
    <div className="card gauge" style={{ padding: 16 }}>
      <Ring frac={frac} color={color}><span style={{ fontSize: size }}>{center}</span></Ring>
      <div className="stack" style={{ gap: 2, minWidth: 0 }}>
        <span style={{ fontFamily: 'var(--display)', fontWeight: 700, fontSize: 16 }}>{title}</span>
        <span className="small muted">{note}</span>
      </div>
    </div>
  )
}
