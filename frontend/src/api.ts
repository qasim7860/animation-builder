// Typed helpers for the local backend API.

export type Stage = 'queued' | 'load' | 'sample' | 'decode' | 'sound' | 'save' | 'done' | 'failed' | 'cancelled'

export interface Version {
  id: string
  label: 'original' | 'with_sound'
  url: string
  thumb_url: string | null
  has_audio: number
  duration: number | null
  is_main: number
}

export interface Asset {
  id: string
  title: string
  prompt: string
  negative: string | null
  pack_id: string
  look: string
  shape: string
  width: number
  height: number
  frames: number
  fps: number
  seed: number
  steps: number
  cfg: number
  sound_mode: 'auto' | 'off'
  sound_prompt: string | null
  reference_id: string | null
  status: string
  error: string | null
  favorite: number
  render_seconds: number | null
  peak_vram: number | null
  peak_ram: number | null
  max_temp: number | null
  created_at: string
  versions: Version[]
  main: Version | null
  has_audio: boolean
  duration: number | null
}

export interface Job {
  id: string
  kind: 'video' | 'sound'
  asset_id: string
  title: string
  look: string
  shape: string
  sound: boolean
  status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled'
  stage: Stage
  step: number
  steps: number
  sound_step?: number
  sound_steps?: number
  pct: number
  eta: number | null
  error: string | null
  thumb: string | null
  est_minutes: number
  render_seconds?: number
}

export interface Look { label: string; frames: number; steps: number; est_minutes: number; available?: boolean; reason?: string }

export interface Pack {
  id: string
  kind: 'video' | 'sound'
  name: string
  tagline: string
  has_audio: boolean
  looks: Record<string, Look>
  shapes: Record<string, [number, number]>
  fps: number | null
  note: string
  status: 'ready' | 'not_installed' | 'needs_ram' | 'docker_memory' | 'too_heavy' | 'not_available'
  reason: string
}

export interface GpuSample {
  t: number
  vram: number
  vram_total: number
  util: number
  temp: number
  power: number | null
  throttle: 'none' | 'power' | 'thermal' | 'hardware'
  ram: number
  ram_total: number
  plugged: boolean | null
  stage: Stage | null
}

export interface SystemInfo {
  gpu: { available: boolean; name: string; driver: string; cuda: string; vram_total_gb: number; ram_total_gb: number }
  latest: GpuSample
  driver_ok: boolean
  required_driver: number
  in_docker: boolean
  engine: { mode: 'comfy' | 'fake'; installed: boolean; running: boolean; error?: string }
  disk_free_gb: number
  library_dir: string
  counts: Counts
}

export interface Counts { all: number; sound: number; silent: number; fav: number }

export interface Reference { id: string; url: string; name: string }

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init)
  if (!r.ok) {
    let msg = `Request failed (${r.status})`
    try {
      const body = await r.json()
      if (body?.detail) msg = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch { /* not json */ }
    throw new Error(msg)
  }
  return r.json() as Promise<T>
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
})

export interface VideoRequest {
  prompt: string
  look: string
  shape: string
  sound: boolean
  sound_prompt?: string | null
  negative?: string | null
  seed?: number | null
  steps?: number | null
  cfg?: number | null
  reference_id?: string | null
}

export const api = {
  system: () => call<SystemInfo>('/api/system'),
  packs: () => call<Pack[]>('/api/packs'),
  gpuHistory: () => call<GpuSample[]>('/api/gpu/history'),
  jobs: () => call<Job[]>('/api/jobs'),
  createJob: (req: VideoRequest) => call<Job>('/api/jobs', json('POST', req)),
  cancelJob: (id: string) => call<{ ok: boolean }>(`/api/jobs/${id}/cancel`, json('POST')),
  assets: (q = '', filter = 'all', limit = 200) =>
    call<{ items: Asset[]; counts: Counts }>(`/api/assets?q=${encodeURIComponent(q)}&filter=${filter}&limit=${limit}`),
  failed: (limit = 5) => call<Asset[]>(`/api/assets/failed?limit=${limit}`),
  asset: (id: string) => call<Asset>(`/api/assets/${id}`),
  patchAsset: (id: string, patch: { favorite?: boolean; title?: string }) => call<Asset>(`/api/assets/${id}`, json('PATCH', patch)),
  trashAsset: (id: string) => call<{ ok: boolean }>(`/api/assets/${id}`, json('DELETE')),
  addSound: (id: string, prompt?: string) => call<Job>(`/api/assets/${id}/sound`, json('POST', { prompt: prompt || null })),
  lastFrame: (id: string) => call<Reference>(`/api/assets/${id}/last-frame`, json('POST')),
  uploadReference: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return call<Reference>('/api/references', { method: 'POST', body: fd })
  },
  startEngine: () => call<SystemInfo['engine']>('/api/engine/start', json('POST')),
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null) return '—'
  const s = Math.round(seconds)
  if (s < 60) return `${s}s`
  return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`
}

export function clipLength(seconds: number | null | undefined): string {
  if (!seconds) return '0:00'
  const s = Math.round(seconds)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}
