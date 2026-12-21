// Live state from the backend's event stream: GPU samples, jobs, library changes.
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, type GpuSample, type Job, type Pack, type SystemInfo } from './api'

interface Live {
  connected: boolean
  gpu: GpuSample | null
  history: GpuSample[]
  jobs: Record<string, Job>
  stageTimes: Record<string, Record<string, number>>
  libraryTick: number
  system: SystemInfo | null
  packs: Pack[]
  refreshSystem: () => void
}

const LiveContext = createContext<Live | null>(null)

export function LiveProvider({ children }: { children: ReactNode }) {
  const [connected, setConnected] = useState(false)
  const [gpu, setGpu] = useState<GpuSample | null>(null)
  const [history, setHistory] = useState<GpuSample[]>([])
  const [jobs, setJobs] = useState<Record<string, Job>>({})
  const [stageTimes, setStageTimes] = useState<Record<string, Record<string, number>>>({})
  const [libraryTick, setLibraryTick] = useState(0)
  const [system, setSystem] = useState<SystemInfo | null>(null)
  const [packs, setPacks] = useState<Pack[]>([])
  const wsRef = useRef<WebSocket | null>(null)

  const refreshSystem = () => {
    api.system().then(setSystem).catch(() => undefined)
    api.packs().then(setPacks).catch(() => undefined)
  }

  useEffect(() => {
    refreshSystem()
    api.gpuHistory().then(setHistory).catch(() => undefined)
    let closed = false
    let retry: number | undefined

    const recordJob = (job: Job) => {
      setJobs((prev) => ({ ...prev, [job.id]: job }))
      setStageTimes((prev) => {
        const cur = prev[job.id] ?? {}
        if (cur[job.stage]) return prev
        return { ...prev, [job.id]: { ...cur, [job.stage]: Date.now() } }
      })
    }

    const connect = () => {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      const ws = new WebSocket(`${proto}://${location.host}/api/events`)
      wsRef.current = ws
      ws.onopen = () => setConnected(true)
      ws.onclose = () => {
        setConnected(false)
        if (!closed) retry = window.setTimeout(connect, 2000)
      }
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data) as { type: string; data: any }
        if (msg.type === 'gpu') {
          const s = msg.data as GpuSample
          setGpu(s)
          setHistory((h) => (h.length >= 600 ? [...h.slice(h.length - 599), s] : [...h, s]))
        } else if (msg.type === 'job') {
          recordJob(msg.data as Job)
        } else if (msg.type === 'hello') {
          ;(msg.data.jobs as Job[]).forEach(recordJob)
          if (msg.data.gpu) setGpu(msg.data.gpu)
        } else if (msg.type === 'asset') {
          setLibraryTick((t) => t + 1)
        } else if (msg.type === 'engine') {
          refreshSystem()
        }
      }
    }
    connect()
    return () => {
      closed = true
      window.clearTimeout(retry)
      wsRef.current?.close()
    }
  }, [])

  const value = useMemo(
    () => ({ connected, gpu, history, jobs, stageTimes, libraryTick, system, packs, refreshSystem }),
    [connected, gpu, history, jobs, stageTimes, libraryTick, system, packs],
  )
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>
}

export function useLive(): Live {
  const ctx = useContext(LiveContext)
  if (!ctx) throw new Error('useLive outside LiveProvider')
  return ctx
}

export function useActiveJobs(): Job[] {
  const { jobs } = useLive()
  return Object.values(jobs).filter((j) => j.status === 'running' || j.status === 'queued')
}
