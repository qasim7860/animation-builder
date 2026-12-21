// Small shared pieces: headline sparks, drawn scenes, ring gauge, confetti, waveform.
import type { CSSProperties, ReactNode } from 'react'

export function Sparks() {
  return (
    <svg className="sparks" aria-hidden="true" width="30" height="30" viewBox="0 0 30 30" fill="none" stroke="#A3D911" strokeWidth="3" strokeLinecap="round">
      <path d="M7 15L3 11" /><path d="M15 9V2" /><path d="M22 15l5-4" />
    </svg>
  )
}

type Layer = [number, number, number, number, string, string, string?]

const SCENES: Record<string, { s1: string; s2: string; layers: Layer[] }> = {
  neon: {
    s1: '#120D2B', s2: '#3E1A5C',
    layers: [
      [0, 6, 22, 64, '2px', '#1E1638'], [74, 2, 26, 68, '2px', '#1A1433'],
      [7, 16, 9, 24, '3px', '#FF4FB8', '0 0 16px #FF4FB8'], [80, 12, 11, 7, '3px', '#4FD8FF', '0 0 14px #4FD8FF'],
      [83, 26, 6, 20, '3px', '#FF7AD9', '0 0 14px #FF7AD9'], [0, 68, 100, 32, '0', '#130E26'],
      [18, 78, 64, 3, '50%', 'rgba(255,79,184,0.5)', '0 0 10px rgba(255,79,184,0.6)'],
      [41, 61, 18, 10, '3px 3px 50% 50%', '#F4F1EA', '0 2px 6px rgba(0,0,0,0.4)'],
    ],
  },
  lighthouse: {
    s1: '#1B2636', s2: '#4D6579',
    layers: [
      [0, 62, 100, 38, '0', '#17324A'], [8, 50, 34, 22, '40% 40% 0 0', '#0D1822'],
      [20, 22, 6, 30, '3px 3px 0 0', '#F2F2F2'], [19, 17, 8, 6, '3px', '#FFE08A', '0 0 18px #FFE08A'],
    ],
  },
}

export function Scene({ name = 'neon', filter, blur }: { name?: keyof typeof SCENES | string; filter?: string; blur?: number }) {
  const sc = SCENES[name] ?? SCENES.neon
  const style: CSSProperties = { background: `linear-gradient(180deg, ${sc.s1}, ${sc.s2})`, filter: [filter, blur ? `blur(${blur}px)` : ''].filter(Boolean).join(' ') || undefined }
  return (
    <span className="scene" style={blur ? { ...style, inset: -24 } : style} aria-hidden="true">
      {sc.layers.map(([l, t, w, h, r, c, g], i) => (
        <span key={i} style={{ left: `${l}%`, top: `${t}%`, width: `${w}%`, height: `${h}%`, borderRadius: r, background: c, boxShadow: g }} />
      ))}
    </span>
  )
}

export function Ring({ frac, color, children, size = 84 }: { frac: number; color: string; children: ReactNode; size?: number }) {
  const r = 34
  const c = 2 * Math.PI * r
  const f = Math.max(0.02, Math.min(1, frac))
  return (
    <div className="ringbox" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox="0 0 84 84" aria-hidden="true">
        <circle cx="42" cy="42" r={r} fill="none" stroke="#EEEBF8" strokeWidth="9" />
        <circle cx="42" cy="42" r={r} fill="none" stroke={color} strokeWidth="9" strokeLinecap="round"
          strokeDasharray={`${(f * c).toFixed(1)} ${c.toFixed(1)}`} transform="rotate(-90 42 42)" style={{ transition: 'stroke-dasharray .8s ease' }} />
      </svg>
      <span className="center">{children}</span>
    </div>
  )
}

const CONFETTI = ['#6A45F5', '#FF6B57', '#C6F432', '#4FD8FF', '#FFC23D', '#FF7AD9']

export function Confetti() {
  return (
    <div className="confetti" aria-hidden="true">
      {Array.from({ length: 18 }, (_, i) => (
        <i key={i} style={{ left: `${3 + i * 5.5}%`, background: CONFETTI[i % CONFETTI.length], animationDelay: `${((i * 0.37) % 2).toFixed(2)}s` }} />
      ))}
    </div>
  )
}

const WAVE = ['#6A45F5', '#8B5CF6', '#C04BE8', '#FF5FA2', '#FF6B57', '#FF9A3D', '#A3D911']

export function Waveform({ seed }: { seed: string }) {
  let n = 0
  for (const ch of seed) n = (n * 31 + ch.charCodeAt(0)) % 997
  return (
    <div className="wave" role="img" aria-label="Sound waveform">
      {Array.from({ length: 48 }, (_, i) => {
        const h = 20 + Math.abs(Math.sin(i * 0.5 + n) * 56 + Math.sin(i * 1.7) * 20)
        return <span key={i} style={{ height: `${Math.min(100, Math.round(h))}%`, background: WAVE[Math.floor((i / 48) * WAVE.length)] }} />
      })}
    </div>
  )
}
