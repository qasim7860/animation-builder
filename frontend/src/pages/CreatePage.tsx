import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { AudioLines, Clock, Cloud, Cpu, Heart, Image as ImageIcon, Laptop, Play, SlidersHorizontal, Sparkles, Zap, Check, AlertTriangle } from 'lucide-react'
import { api, clipLength, type Asset, type Reference } from '../api'
import { useLive } from '../store'
import { Scene, Sparks } from '../components/Bits'

const IDEAS = [
  'A paper boat drifting down a rain-soaked neon street at dusk, slow tracking shot',
  'A tiny dragon learning to fly over a sunflower field, golden afternoon light, follow shot',
  'A robot barista making latte art in a busy café, steam swirling, close-up handheld shot',
  'A sleepy cat astronaut floating through a cozy space station, warm lamps, slow drift',
  'Waves crashing against a lighthouse during a night storm, beam sweeping through the rain, wide shot',
]

const VIBES = [
  { id: 'cozy', label: 'Cozy', icon: <Heart size={16} color="#FF6B57" />, words: 'cozy warm atmosphere, soft golden light' },
  { id: 'epic', label: 'Epic', icon: <Zap size={16} color="#6E9E00" />, words: 'epic cinematic scale, dramatic lighting, sweeping camera' },
  { id: 'dreamy', label: 'Dreamy', icon: <Cloud size={16} color="#6A45F5" />, words: 'dreamy soft focus, pastel colors, gentle slow motion' },
]

const LOOK_FILTERS: Record<string, string> = {
  fast: 'grayscale(0.8) contrast(0.85) brightness(1.2) blur(0.6px)',
  sketch: 'grayscale(0.55) contrast(0.9) brightness(1.15)',
  great: 'none',
  magic: 'saturate(1.4) contrast(1.12)',
}

export interface Prefill {
  prompt?: string
  look?: string
  shape?: string
  sound?: boolean
  picture?: Reference | null
}

export default function CreatePage() {
  const { packs, system } = useLive()
  const navigate = useNavigate()
  const location = useLocation()
  const prefill = (location.state ?? {}) as Prefill

  const [prompt, setPrompt] = useState(prefill.prompt ?? IDEAS[0])
  const [idea, setIdea] = useState(0)
  const [vibes, setVibes] = useState<Record<string, boolean>>({})
  const [picture, setPicture] = useState<Reference | null>(prefill.picture ?? null)
  const [look, setLook] = useState(prefill.look ?? 'great')
  const [shape, setShape] = useState(prefill.shape ?? 'wide')
  const [sound, setSound] = useState(prefill.sound ?? true)
  const [soundPrompt, setSoundPrompt] = useState('')
  const [showSoundPrompt, setShowSoundPrompt] = useState(false)
  const [advanced, setAdvanced] = useState(false)
  const [seed, setSeed] = useState('')
  const [steps, setSteps] = useState('')
  const [negative, setNegative] = useState('')
  const [dragging, setDragging] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [recent, setRecent] = useState<Asset[]>([])
  const fileRef = useRef<HTMLInputElement>(null)

  const video = packs.find((p) => p.kind === 'video' && p.looks && Object.keys(p.looks).length)
  const locked = packs.filter((p) => p.kind === 'video' && p.status === 'needs_ram').length
  const looks = video ? Object.entries(video.looks) : []
  const currentLook = video?.looks[look]

  useEffect(() => {
    api.assets('', 'all', 3).then((r) => setRecent(r.items)).catch(() => undefined)
  }, [])

  useEffect(() => {
    if (location.state) window.history.replaceState({}, '')
  }, [location.state])

  const finalPrompt = useMemo(() => {
    const extra = VIBES.filter((v) => vibes[v.id]).map((v) => v.words)
    return [prompt.trim(), ...extra].filter(Boolean).join(', ')
  }, [prompt, vibes])

  async function addFile(file: File | undefined) {
    if (!file) return
    setError(null)
    try {
      setPicture(await api.uploadReference(file))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      const job = await api.createJob({
        prompt: finalPrompt, look, shape, sound,
        sound_prompt: sound && soundPrompt.trim() ? soundPrompt.trim() : null,
        negative: negative.trim() || null,
        seed: seed.trim() ? Number(seed) : null,
        steps: steps.trim() ? Number(steps) : null,
        reference_id: picture?.id ?? null,
      })
      navigate(`/render/${job.id}`)
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  const engineMissing = system && system.engine.mode === 'comfy' && !system.engine.installed
  const fits = video?.status === 'ready'

  return (
    <div className="layout">
      <section className="main-col" aria-label="Create a video">
        <div className="page-head">
          <h1 className="h1">What should we make today?<Sparks /></h1>
          <p className="sub">Type an idea. We handle the tricky settings.</p>
        </div>

        {engineMissing && (
          <div className="banner banner-yellow" role="status">
            <span className="text"><AlertTriangle size={18} color="#B45309" /> The video engine is still being set up. You can explore, but rendering will wait until it's installed.</span>
          </div>
        )}

        <div className="card pad-lg stack" style={{ gap: 18 }}>
          <div className="prompt-row">
            <label>
              <span className="sr-only">Describe your video</span>
              <textarea className="textarea" rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit() }} />
            </label>
            {picture ? (
              <div className="picture">
                <img src={picture.url} alt="Start picture" />
                <span className="label">Picture → video</span>
                <button type="button" className="remove" onClick={() => setPicture(null)}>Remove</button>
              </div>
            ) : (
              <button type="button" className={`dropzone${dragging ? ' drag' : ''}`} onClick={() => fileRef.current?.click()}
                onDragOver={(e) => { e.preventDefault(); setDragging(true) }} onDragLeave={() => setDragging(false)}
                onDrop={(e) => { e.preventDefault(); setDragging(false); addFile(e.dataTransfer.files[0]) }}>
                <span className="dropzone-icon"><ImageIcon size={22} /></span>
                <span>Drop a picture to<br />animate it</span>
              </button>
            )}
            <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => addFile(e.target.files?.[0])} />
          </div>

          <div className="row" role="group" aria-label="Idea starters">
            <button type="button" className="chip chip-violet" onClick={() => { const i = (idea + 1) % IDEAS.length; setIdea(i); setPrompt(IDEAS[i]) }}>
              <Sparkles size={16} /> Surprise me
            </button>
            {VIBES.map((v) => (
              <button key={v.id} type="button" className={`chip${vibes[v.id] ? ' on' : ''}`} aria-pressed={!!vibes[v.id]}
                onClick={() => setVibes({ ...vibes, [v.id]: !vibes[v.id] })}>
                {v.icon} {v.label}
              </button>
            ))}
          </div>

          <div className="divider" />

          <div className="spread">
            <h2 className="h2" style={{ fontSize: 22 }}>Pick a look</h2>
            <div className="seg" role="group" aria-label="Shape">
              {[['wide', 'Wide 16:9', 18, 11], ['tall', 'Tall 9:16', 11, 17]].map(([id, label, w, h]) => (
                <button key={id} type="button" className={shape === id ? 'on' : ''} aria-pressed={shape === id} onClick={() => setShape(id as string)}>
                  <span className="shape-icon" style={{ width: w as number, height: h as number }} aria-hidden="true" /> {label}
                </button>
              ))}
            </div>
          </div>

          <div className="look-grid" role="group" aria-label="Look">
            {looks.map(([id, l]) => (
              <button key={id} type="button" className={`look-card${look === id ? ' on' : ''}`} aria-pressed={look === id} onClick={() => setLook(id)}
                disabled={l.available === false} title={l.available === false ? l.reason : undefined}>
                <span className="thumb" style={{ borderRadius: 12 }}><Scene name="neon" filter={LOOK_FILTERS[id]} /></span>
                <span className="name">{l.label} <span className="muted" style={{ fontWeight: 500 }}>· {Math.round(l.frames / (video?.fps ?? 24))}s</span></span>
                {l.available === false && <span className="small muted">{l.reason}</span>}
                {look === id && <span className="check-badge" aria-hidden="true"><Check size={13} strokeWidth={3.2} /></span>}
              </button>
            ))}
          </div>

          <div className="sound-row">
            <button type="button" role="switch" aria-checked={sound} aria-label="Add sound automatically" className={`switch${sound ? ' on' : ''}`} onClick={() => setSound(!sound)} />
            <AudioLines size={18} aria-hidden="true" />
            <span style={{ fontWeight: 600 }}>Add sound automatically</span>
            {sound && (
              <button type="button" className="btn-ghost btn" style={{ minHeight: 32, padding: '0 10px', fontSize: 13 }} onClick={() => setShowSoundPrompt(!showSoundPrompt)}>
                {showSoundPrompt ? 'Use the video idea' : 'Describe the sound'}
              </button>
            )}
            <span className="small muted" style={{ marginLeft: 'auto' }}>
              {sound ? 'This model makes silent clips. We add matching sound after.' : 'Your video will stay silent.'}
            </span>
            {sound && showSoundPrompt && (
              <label className="field" style={{ flexBasis: '100%' }}>
                Sound description
                <input className="input" value={soundPrompt} onChange={(e) => setSoundPrompt(e.target.value)} placeholder="rain on pavement, distant thunder, soft traffic hum" />
              </label>
            )}
          </div>

          <div className="row">
            <button type="button" className="btn btn-primary btn-big" onClick={submit} disabled={busy || !prompt.trim()}>
              <Sparkles size={20} /> {busy ? 'Starting…' : 'Make my video'}
            </button>
            {currentLook && <span className="tag tag-coral"><Clock size={15} /> ~{currentLook.est_minutes} min{sound ? ' + ~2 min sound' : ''}</span>}
            {fits ? <span className="tag tag-lime"><Laptop size={15} /> Fits your laptop</span>
              : video && <span className="tag tag-yellow"><AlertTriangle size={15} /> {video.reason}</span>}
            <button type="button" className="btn btn-ghost" style={{ marginLeft: 'auto', fontSize: 13 }} aria-expanded={advanced} onClick={() => setAdvanced(!advanced)}>
              <SlidersHorizontal size={15} /> Fine-tune settings
            </button>
          </div>
          {error && <p className="error-text" role="alert" style={{ margin: 0 }}>{error}</p>}
          {advanced && (
            <div className="advanced">
              <label className="field">Seed<input className="input" inputMode="numeric" value={seed} onChange={(e) => setSeed(e.target.value.replace(/\D/g, ''))} placeholder="Random" /></label>
              <label className="field">Steps<input className="input" inputMode="numeric" value={steps} onChange={(e) => setSteps(e.target.value.replace(/\D/g, ''))} placeholder={`${currentLook?.steps ?? 20} (from the look)`} /></label>
              <label className="field" style={{ gridColumn: 'span 2' }}>Avoid<input className="input" value={negative} onChange={(e) => setNegative(e.target.value)} placeholder="Leave empty for the model's tuned list" /></label>
            </div>
          )}
        </div>
      </section>

      <aside className="side-col" aria-label="Model and recent videos">
        <div className="card model-card">
          <span className="tile-icon"><Cpu size={20} /></span>
          <span className="stack" style={{ gap: 0, minWidth: 0 }}>
            <span style={{ fontWeight: 700 }}>Model: {video?.name ?? '…'} <span className="muted" style={{ fontWeight: 500 }}>· {video?.status === 'ready' ? 'Best for your laptop' : video?.reason}</span></span>
            {locked > 0 && <Link to="/health" className="small" style={{ textDecoration: 'none' }}>{locked} more unlock with 32 GB RAM</Link>}
          </span>
        </div>

        <div className="card stack">
          <div className="spread"><h2 className="h2">Recent</h2><Link to="/library" className="small" style={{ fontWeight: 600, textDecoration: 'none' }}>See all</Link></div>
          {recent.length === 0 && <p className="muted small" style={{ margin: 0 }}>Your videos will show up here.</p>}
          {recent.map((a) => (
            <Link key={a.id} to={`/library?select=${a.id}`} className="thumb" aria-label={a.title}>
              {a.main?.thumb_url ? <img src={a.main.thumb_url} alt="" /> : <Scene />}
              <span className="play-dot"><Play size={12} fill="#fff" /></span>
              <span className="dur">{clipLength(a.duration)}</span>
            </Link>
          ))}
        </div>
      </aside>
    </div>
  )
}
