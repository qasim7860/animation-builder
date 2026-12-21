import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { AudioLines, Cpu, Download, Heart, Monitor, Play, RefreshCw, Search, Sparkles, Sprout, Timer, Trash2, Upload, VolumeX } from 'lucide-react'
import { api, clipLength, formatDuration, type Asset, type Counts } from '../api'
import { useActiveJobs, useLive } from '../store'
import { Sparks, Waveform } from '../components/Bits'
import type { Prefill } from './CreatePage'

const FILTERS = [
  { id: 'all', label: 'All', icon: null },
  { id: 'sound', label: 'With sound', icon: <AudioLines size={15} /> },
  { id: 'silent', label: 'Silent', icon: <VolumeX size={15} /> },
  { id: 'fav', label: 'Favourites', icon: <Heart size={15} color="#FF6B57" /> },
] as const

export default function LibraryPage() {
  const { libraryTick, packs } = useLive()
  const active = useActiveJobs().filter((j) => j.kind === 'video')
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [debounced, setDebounced] = useState('')
  const [filter, setFilter] = useState('all')
  const [items, setItems] = useState<Asset[]>([])
  const [counts, setCounts] = useState<Counts>({ all: 0, sound: 0, silent: 0, fav: 0 })
  const [loaded, setLoaded] = useState(false)
  const [version, setVersion] = useState<'with_sound' | 'original'>('with_sound')
  const [notice, setNotice] = useState<string | null>(null)
  const selectedId = params.get('select')
  const importRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(query), 250)
    return () => window.clearTimeout(t)
  }, [query])

  useEffect(() => {
    api.assets(debounced, filter).then((r) => { setItems(r.items); setCounts(r.counts); setLoaded(true) }).catch(() => setLoaded(true))
  }, [debounced, filter, libraryTick])

  const selected = useMemo(() => items.find((a) => a.id === selectedId) ?? items[0] ?? null, [items, selectedId])

  useEffect(() => { setVersion('with_sound') }, [selected?.id])

  const packName = (id: string) => packs.find((p) => p.id === id)?.name ?? id
  const shown = selected
    ? (selected.versions.find((v) => v.label === version) ?? selected.versions.find((v) => v.label === 'original') ?? selected.main)
    : null
  const playingSound = !!shown?.has_audio

  async function toggleFav(a: Asset) {
    const updated = await api.patchAsset(a.id, { favorite: !a.favorite })
    setItems((list) => list.map((x) => (x.id === a.id ? updated : x)))
    setCounts((c) => ({ ...c, fav: c.fav + (updated.favorite ? 1 : -1) }))
  }

  async function sound(a: Asset) {
    try {
      await api.addSound(a.id)
      setNotice('Adding sound. It shows up here as a new version when it finishes.')
    } catch (e) {
      setNotice((e as Error).message)
    }
  }

  async function continueShot(a: Asset) {
    try {
      const ref = await api.lastFrame(a.id)
      navigate('/', { state: { picture: ref, prompt: a.prompt, look: a.look, shape: a.shape } satisfies Prefill })
    } catch (e) {
      setNotice((e as Error).message)
    }
  }

  async function trash(a: Asset) {
    await api.trashAsset(a.id)
    setItems((list) => list.filter((x) => x.id !== a.id))
    setParams({})
  }

  async function importPicture(file: File | undefined) {
    if (!file) return
    try {
      const ref = await api.uploadReference(file)
      navigate('/', { state: { picture: ref } satisfies Prefill })
    } catch (e) {
      setNotice((e as Error).message)
    }
  }

  return (
    <div className="layout">
      <section className="main-col" aria-label="Videos">
        <h1 className="h1" style={{ marginTop: 6 }}>Your videos<Sparks /></h1>
        <div className="row" style={{ gap: 12 }}>
          <label className="search">
            <Search size={18} color="#6A45F5" />
            <span className="sr-only">Search your videos</span>
            <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search prompts and titles" />
          </label>
          <button type="button" className="btn" style={{ minHeight: 52, borderRadius: 999 }} onClick={() => importRef.current?.click()}>
            <Upload size={18} color="#6A45F5" /> Import a picture
          </button>
          <input ref={importRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => importPicture(e.target.files?.[0])} />
        </div>

        <div className="filters" role="group" aria-label="Filter">
          {FILTERS.map((f) => (
            <button key={f.id} type="button" className={`filter${filter === f.id ? ' on' : ''}`} aria-pressed={filter === f.id} onClick={() => setFilter(f.id)}>
              {f.icon}{f.label} <span className="count">{counts[f.id]}</span>
            </button>
          ))}
        </div>

        {notice && <div className="banner banner-yellow" role="status"><span className="text">{notice}</span><button type="button" className="btn btn-ghost" onClick={() => setNotice(null)}>OK</button></div>}

        {loaded && items.length === 0 && active.length === 0 ? (
          <div className="card empty">
            <h2 className="h2">{debounced || filter !== 'all' ? 'Nothing matches that' : 'No videos yet'}</h2>
            <p className="muted" style={{ margin: 0 }}>{debounced || filter !== 'all' ? 'Try another word or filter.' : 'Everything you make is saved here with its prompt and settings.'}</p>
            {!debounced && filter === 'all' && <Link to="/" className="btn btn-primary"><Sparkles size={16} /> Make your first video</Link>}
          </div>
        ) : (
          <div className="video-grid">
            {active.map((j) => (
              <Link key={j.id} to={`/render/${j.id}`} className="vcard rendering" style={{ textDecoration: 'none', color: 'inherit' }}>
                <span className="thumb">{j.status === 'queued' ? 'Waiting…' : `Rendering ${j.pct}%`}</span>
                <span className="title">{j.title}</span>
                <span className="foot tiny muted" style={{ minHeight: 36 }}>{j.look}</span>
              </Link>
            ))}
            {items.map((a) => (
              <VideoCard key={a.id} asset={a} selected={selected?.id === a.id}
                onSelect={() => setParams({ select: a.id })} onFav={() => toggleFav(a)} />
            ))}
          </div>
        )}
      </section>

      {selected && shown && (
        <aside className="side-col" aria-label="Video details" style={{ flexBasis: 380 }}>
          <div className="card stack detail" style={{ padding: 14, gap: 14 }}>
            <video key={shown.url} src={shown.url} poster={shown.thumb_url ?? undefined} controls playsInline loop />
            {selected.versions.length > 1 && (
              <div className="seg soft solid" role="group" aria-label="Version" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr' }}>
                <button type="button" className={version === 'original' ? 'on' : ''} aria-pressed={version === 'original'} onClick={() => setVersion('original')}>Original</button>
                <button type="button" className={version === 'with_sound' ? 'on' : ''} aria-pressed={version === 'with_sound'} onClick={() => setVersion('with_sound')}>With sound</button>
              </div>
            )}
            {playingSound ? <Waveform seed={selected.id} /> : (
              <div className="banner banner-yellow" style={{ padding: '10px 12px', fontWeight: 500 }}>
                <span className="small">{selected.has_audio ? 'This is the silent original. Sound was added in the other version.' : 'This video is silent.'}</span>
                {!selected.has_audio && <button type="button" className="btn btn-dark" style={{ minHeight: 36 }} onClick={() => sound(selected)}>Add sound</button>}
              </div>
            )}
            <div className="stack" style={{ gap: 4 }}>
              <h2 className="h2" style={{ fontSize: 22 }}>{selected.title}</h2>
              <p className="small muted" style={{ margin: 0 }}>{selected.prompt}</p>
            </div>
            <div className="facts">
              <span><Cpu size={16} />{packName(selected.pack_id)}</span>
              <span><Monitor size={16} />{selected.width} × {selected.height}</span>
              <span><Sprout size={16} />Seed {selected.seed}</span>
              <span><Timer size={16} />Render {formatDuration(selected.render_seconds)}</span>
            </div>
            <button type="button" className="btn btn-primary" style={{ minHeight: 50, fontSize: 15 }}
              onClick={() => navigate('/', { state: { prompt: selected.prompt, look: selected.look, shape: selected.shape, sound: selected.sound_mode === 'auto' } satisfies Prefill })}>
              <Sparkles size={18} /> Make another like this
            </button>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              <button type="button" className="btn" onClick={() => sound(selected)}><RefreshCw size={16} color="#FF6B57" /> {selected.has_audio ? 'Redo sound' : 'Add sound'}</button>
              <button type="button" className="btn" onClick={() => continueShot(selected)}><Play size={16} color="#6E9E00" /> Continue this shot</button>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: 10 }}>
              <a className="btn" href={shown.url} download={`${selected.title}${shown.label === 'with_sound' ? '' : ' (silent)'}.mp4`}><Download size={16} color="#6A45F5" /> Download</a>
              <button type="button" className="btn btn-ghost" aria-label="Move to trash" onClick={() => trash(selected)}><Trash2 size={16} /></button>
            </div>
          </div>
        </aside>
      )}
    </div>
  )
}

function VideoCard({ asset, selected, onSelect, onFav }: { asset: Asset; selected: boolean; onSelect: () => void; onFav: () => void }) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const [hover, setHover] = useState(false)
  const main = asset.main
  return (
    <div className={`vcard${selected ? ' selected' : ''}`} onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
      <button type="button" className="open" onClick={onSelect} aria-pressed={selected} aria-label={asset.title}>
        <span className={`thumb${asset.shape === 'tall' ? ' tall' : ''}`}>
          {main?.thumb_url && <img src={main.thumb_url} alt="" loading="lazy" />}
          {hover && main && <video ref={videoRef} src={main.url} autoPlay muted loop playsInline />}
          <span className="play-dot"><Play size={11} fill="#fff" /></span>
          <span className="dur">{clipLength(asset.duration)}</span>
        </span>
      </button>
      <span className="title">{asset.title}</span>
      <span className="foot">
        {asset.has_audio ? <AudioLines size={18} aria-label="Has sound" /> : <VolumeX size={18} color="#6B6780" aria-label="Silent" />}
        <button type="button" className="heart" aria-pressed={!!asset.favorite} aria-label={asset.favorite ? 'Remove from favourites' : 'Add to favourites'} onClick={onFav}>
          <Heart size={18} fill={asset.favorite ? '#FF6B57' : 'none'} />
        </button>
      </span>
    </div>
  )
}
