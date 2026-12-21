import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Check, Cpu, Laptop, Menu, Smile, Meh, Square, Thermometer, Zap, AlertTriangle } from 'lucide-react'
import { api, formatDuration, type Asset, type Job } from '../api'
import { useActiveJobs, useLive } from '../store'
import { Confetti, Scene, Sparks } from '../components/Bits'

const STEP_DEFS = [
  { stage: 'load', label: 'Wake up the model' },
  { stage: 'sample', label: 'Paint the frames' },
  { stage: 'decode', label: 'Stitch the video' },
  { stage: 'sound', label: 'Add sound' },
  { stage: 'save', label: 'Save to library' },
] as const

const HEADLINES: Record<string, string> = {
  queued: 'Waiting in line…',
  load: 'Waking things up…',
  sample: 'Painting your frames…',
  decode: 'Stitching it together…',
  sound: 'Adding sound…',
  save: 'Saving it…',
  done: 'Ta-da! Your video is ready',
  failed: "That one didn't work",
  cancelled: 'Stopped',
}

export default function RenderPage() {
  const { id = '' } = useParams()
  const { jobs, gpu, stageTimes } = useLive()
  const queued = useActiveJobs().filter((j) => j.status === 'queued' && j.id !== id)
  const navigate = useNavigate()
  const [fallback, setFallback] = useState<Job | null>(null)
  const [asset, setAsset] = useState<Asset | null>(null)
  const job = jobs[id] ?? fallback

  useEffect(() => {
    if (!jobs[id]) api.jobs().then((all) => setFallback(all.find((j) => j.id === id) ?? null)).catch(() => undefined)
  }, [id, jobs])

  useEffect(() => {
    if (job?.status === 'done') api.asset(job.asset_id).then(setAsset).catch(() => undefined)
  }, [job?.status, job?.asset_id])

  if (!job) {
    return (
      <div className="card empty">
        <h1 className="h2">Looking for that render…</h1>
        <p className="muted">If the app restarted, it may have finished already.</p>
        <Link to="/library" className="btn btn-primary">Open the library</Link>
      </div>
    )
  }

  const stage = job.status === 'queued' ? 'queued' : job.stage
  const done = job.status === 'done'
  const steps = STEP_DEFS.filter((s) => s.stage !== 'sound' || job.sound).filter((s) => job.kind === 'video' || s.stage === 'sound' || s.stage === 'save')
  const order = steps.map((s) => s.stage as string)
  const curIdx = done ? order.length : order.indexOf(stage)
  const times = stageTimes[job.id] ?? {}
  const sampling = stage === 'sample'
  const blur = done ? 0 : sampling ? Math.round(18 * (1 - job.step / Math.max(1, job.steps))) : 18
  const eta = job.eta != null ? (job.eta >= 60 ? `about ${Math.ceil(job.eta / 60)} min left` : `about ${job.eta}s left`) : 'working out the time…'

  const vramTotal = gpu?.vram_total || 8
  const temp = gpu?.temp ?? 0
  const effort = gpu?.util ?? 0
  const working = job.status === 'running'
  const mood = !working ? 'Relaxing · all done' : temp >= 85 ? 'Getting hot · check the vents' : effort > 60 ? 'Working hard · all normal' : 'Warming up · all normal'

  function stepMeta(s: string, i: number): string {
    if (i < curIdx) {
      const start = times[s]
      const next = order[i + 1] ? times[order[i + 1]] : times.done
      return start && next ? formatDuration((next - start) / 1000) : 'done'
    }
    if (i === curIdx) return s === 'sample' ? `${job!.step} / ${job!.steps}` : s === 'sound' && job!.sound_steps ? `${job!.sound_step} / ${job!.sound_steps}` : 'now'
    return '—'
  }

  return (
    <div className="layout">
      <section className="main-col" aria-label="Progress">
        <div className="page-head">
          <h1 className="h1">{HEADLINES[stage] ?? 'Working…'}<Sparks /></h1>
          <p className="sub">
            {done ? `Finished in ${formatDuration(job.render_seconds)}${job.sound ? ' · sound added automatically' : ''}`
              : job.status === 'failed' ? 'Nothing was lost. Your settings are saved in the library.'
              : job.status === 'cancelled' ? 'The render was stopped.'
              : `${job.pct}% done · ${eta}`}
          </p>
        </div>

        <div className="card stack" style={{ padding: 14, gap: 14 }}>
          <div className="preview">
            {done && asset?.main ? (
              <video src={asset.main.url} autoPlay loop muted={false} controls playsInline />
            ) : (
              <span className="blur" style={{ position: 'absolute', inset: 0 }}><Scene blur={blur} /></span>
            )}
            {!done && (
              <span className="label">
                {stage === 'queued' ? 'In the queue' : sampling ? `Painting frames · step ${job.step} of ${job.steps}` : stage === 'load' ? 'Loading the model…' : stage === 'sound' ? 'Listening to the video…' : 'Almost there…'}
              </span>
            )}
            {done && <Confetti />}
          </div>
          {!done && (
            <div className="progress" role="progressbar" aria-label="Overall progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={job.pct}>
              <div className="fill" style={{ width: `${job.pct}%` }} />
              <span className="pct" style={{ color: job.pct > 52 ? '#fff' : 'var(--ink)' }}>{job.pct}%</span>
            </div>
          )}
        </div>

        {done && (
          <div className="banner banner-green">
            <span className="text"><Check size={20} /> Saved to your library{job.sound ? ' with sound. The silent original is kept too.' : '.'}</span>
            <span className="row">
              <Link to="/" className="btn">Make another</Link>
              <Link to={`/library?select=${job.asset_id}`} className="btn btn-primary">Watch it</Link>
            </span>
          </div>
        )}
        {job.status === 'failed' && (
          <div className="banner banner-red" role="alert">
            <span className="text"><AlertTriangle size={20} /> {job.error}</span>
            <button type="button" className="btn" onClick={() => navigate('/', { state: { look: 'sketch' } })}>Try again with Quick sketch</button>
          </div>
        )}
      </section>

      <aside className="side-col" aria-label="Job details">
        <div className="card">
          <h2 className="h2" style={{ marginBottom: 6 }}>Steps</h2>
          <div className="steps">
            {steps.map((s, i) => {
              const state = i < curIdx ? 'done' : i === curIdx && working ? 'active' : ''
              return (
                <div key={s.stage} className={`step ${state}`}>
                  <span className="ring">{state === 'done' && <Check size={11} strokeWidth={3.4} />}{state === 'active' && <span style={{ width: 8, height: 8, borderRadius: '50%', background: '#fff' }} />}</span>
                  <span className="label">{s.label}</span>
                  <span className="meta">{stepMeta(s.stage, i)}</span>
                </div>
              )
            })}
          </div>
        </div>

        <div className="card stack">
          <h2 className="h2">Laptop mood</h2>
          <div className="mood">
            <span className="tile-icon">{working ? <Meh size={22} /> : <Smile size={22} />}</span>
            <span className="tag tag-soft">{mood}</span>
          </div>
          <div className="meter"><Cpu size={18} color="#6A45F5" /><span>Memory</span><span className="track"><span className="bar" style={{ display: 'block', width: `${((gpu?.vram ?? 0) / vramTotal) * 100}%`, background: '#6A45F5' }} /></span><span className="val">{(gpu?.vram ?? 0).toFixed(1)} / {Math.round(vramTotal)} GB</span></div>
          <div className="meter"><Thermometer size={18} color="#FF6B57" /><span>Heat</span><span className="track"><span className="bar" style={{ display: 'block', width: `${temp}%`, background: '#FF6B57' }} /></span><span className="val">{temp}°C</span></div>
          <div className="meter"><Zap size={18} color="#6E9E00" /><span>Effort</span><span className="track"><span className="bar" style={{ display: 'block', width: `${effort}%`, background: '#6A45F5' }} /></span><span className="val">{effort}%</span></div>
          <div className="row" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr' }}>
            <Link to="/library" className="btn"><Laptop size={16} /> Run in background</Link>
            <button type="button" className="btn btn-coral" disabled={!working && job.status !== 'queued'} onClick={() => api.cancelJob(job.id).catch(() => undefined)}>
              <Square size={14} /> Stop
            </button>
          </div>
        </div>

        <div className="card stack">
          <h2 className="h2">Up next</h2>
          {queued.length === 0 && <p className="muted small" style={{ margin: 0 }}>Nothing waiting. Start another from Create and it lines up here.</p>}
          {queued.map((q) => (
            <div key={q.id} className="queue-item">
              <span className="mini"><Scene name="lighthouse" /></span>
              <span className="stack" style={{ gap: 0, flex: 1, minWidth: 0 }}>
                <span style={{ fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{q.title}</span>
                <span className="tiny muted">{q.look} · {q.shape === 'tall' ? 'Tall' : 'Wide'} · {q.sound ? 'Auto sound' : 'Sound off'}</span>
              </span>
              <button type="button" className="heart" aria-label={`Remove ${q.title} from the queue`} onClick={() => api.cancelJob(q.id)}><Menu size={16} color="#6B6780" /></button>
            </div>
          ))}
        </div>
      </aside>
    </div>
  )
}
