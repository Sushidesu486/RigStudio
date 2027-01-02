import { useEffect, useMemo, useRef, useState } from 'react'
import { Box, CircleHelp, Cpu, Layers, Play, RotateCcw, Save, Scissors, SlidersHorizontal, Sparkles, Wind } from 'lucide-react'
import { getCurrentDesign, getHealth, getTask, previewAssembly, RevisionConflictError, startSimulation, syncCurrentDesign } from './api'
import { ControlPanel } from './components/ControlPanel'
import { ResultPanel } from './components/ResultPanel'
import { SceneView } from './components/SceneView'
import type { AgentSnapshot, AssemblyReport, HealthStatus, Result, SimulationRequest, Snapshot, TaskStatus } from './types'
import './styles.css'

const defaultConfig: SimulationRequest = { chassis: { preset: 'Shiny Snake S300 Pro (top dual exhaust)', length_mm: 310, width_mm: 134, height_mm: 205, side_panel_open_area: .42, cpu_duct: true }, thermal: { cpu_watts: 85, gpu_watts: 160, psu_watts: 45, ambient_c: 25 }, hardware: { cpu_name: 'AXP90-X53', gpu_name: 'Palit GeForce RTX 4060 Ti Dual OC 8GB', gpu_length_mm: 249.9, gpu_width_mm: 123.5, gpu_height_mm: 40.1, psu_name: 'SFX-L 600W', psu_length_mm: 125, psu_width_mm: 100, psu_height_mm: 63, cpu_position_mm: { x: 155, y: 10, z: 78 }, gpu_position_mm: { x: 58.1, y: 70, z: 35 }, psu_position_mm: { x: 5, y: 2, z: 85 }, cpu_fan_rpm: 1800, top_fans: [{ rpm: 1600, direction: 'exhaust', enabled: true }, { rpm: 1600, direction: 'exhaust', enabled: true }], bottom_fans: [{ rpm: 1200, direction: 'intake', enabled: true }] }, max_steps: 5000, refinement_level: 2, convergence_profile: 'standard' }
const emptyTask: TaskStatus = { task_id: '', status: 'succeeded', progress: 0, message: 'Ready to solve', residuals: [] }

export default function App() {
  const [config, setConfig] = useState(defaultConfig)
  const [task, setTask] = useState<TaskStatus>(emptyTask)
  const [result, setResult] = useState<Result>()
  const [snapshots, setSnapshots] = useState<Snapshot[]>([])
  const [assembly, setAssembly] = useState<AssemblyReport>()
  const [health, setHealth] = useState<HealthStatus | null>(null)
  const [healthError, setHealthError] = useState(false)
  const [mode, setMode] = useState<'layout' | 'cfd'>('layout')
  const [clip, setClip] = useState(0)
  const [busy, setBusy] = useState(false)
  const [syncNotice, setSyncNotice] = useState<string | null>(null)

  const revisionRef = useRef<number | null>(null)
  const hydratedRef = useRef(false)
  const userEditedRef = useRef(false)
  const skipNextSyncRef = useRef(false)
  const syncInFlightRef = useRef(false)
  const pendingSyncRef = useRef<{ config: SimulationRequest; mode: 'layout' | 'cfd'; clip: number } | null>(null)
  const noticeTimerRef = useRef<number | null>(null)

  const showSyncNotice = (message: string) => {
    setSyncNotice(message)
    if (noticeTimerRef.current !== null) window.clearTimeout(noticeTimerRef.current)
    noticeTimerRef.current = window.setTimeout(() => {
      setSyncNotice(null)
      noticeTimerRef.current = null
    }, 6000)
  }

  const applyServerSnapshot = (snapshot: AgentSnapshot, hydrateDesign: boolean) => {
    revisionRef.current = snapshot.revision
    setAssembly(snapshot.assembly)
    if (hydrateDesign && snapshot.scheme) {
      skipNextSyncRef.current = true
      setConfig(snapshot.scheme)
      if (snapshot.view?.mode === 'layout' || snapshot.view?.mode === 'cfd') setMode(snapshot.view.mode)
      if (typeof snapshot.view?.clip === 'number') setClip(snapshot.view.clip)
    }
  }

  const handleConfigChange = (next: SimulationRequest) => {
    userEditedRef.current = true
    setConfig(next)
  }
  const handleModeChange = (next: 'layout' | 'cfd') => {
    userEditedRef.current = true
    setMode(next)
  }
  const handleClipChange = (next: number) => {
    userEditedRef.current = true
    setClip(next)
  }

  const engineOnline = health !== null && !healthError && health.status === 'ok'
  const canRun = !busy && task.status !== 'running' && task.status !== 'queued' && engineOnline

  useEffect(() => {
    let cancelled = false
    const poll = async () => {
      try {
        const next = await getHealth()
        if (!cancelled) { setHealth(next); setHealthError(false) }
      } catch {
        if (!cancelled) { setHealth(null); setHealthError(true) }
      }
    }
    void poll()
    const timer = window.setInterval(() => { void poll() }, 15000)
    return () => { cancelled = true; window.clearInterval(timer) }
  }, [])

  useEffect(() => {
    let cancelled = false
    void getCurrentDesign()
      .then(snapshot => {
        if (cancelled) return
        hydratedRef.current = true
        applyServerSnapshot(snapshot, !userEditedRef.current)
      })
      .catch(() => {
        if (!cancelled) hydratedRef.current = true
      })
    return () => {
      cancelled = true
      if (noticeTimerRef.current !== null) window.clearTimeout(noticeTimerRef.current)
    }
  }, [])

  useEffect(() => {
    if (!task.task_id || (task.status !== 'queued' && task.status !== 'running')) return
    const timer = window.setInterval(async () => { try { const next = await getTask(task.task_id); setTask(next); if (next.result) { setResult(next.result); setMode('cfd') } if (next.status === 'succeeded' || next.status === 'failed') { setBusy(false); window.clearInterval(timer) } } catch (error) { setTask(prev => ({ ...prev, status: 'failed', message: error instanceof Error ? error.message : 'Network error' })); setBusy(false); window.clearInterval(timer) } }, 700)
    return () => window.clearInterval(timer)
  }, [task.task_id, task.status])

  useEffect(() => {
    if (skipNextSyncRef.current) {
      skipNextSyncRef.current = false
      return
    }
    if (!hydratedRef.current || revisionRef.current === null) return
    let cancelled = false
    const flush = (payload: { config: SimulationRequest; mode: 'layout' | 'cfd'; clip: number }) => {
      if (syncInFlightRef.current) {
        pendingSyncRef.current = payload
        return
      }
      syncInFlightRef.current = true
      void syncCurrentDesign(payload.config, payload.mode, payload.clip, revisionRef.current)
        .then(snapshot => {
          if (cancelled) return
          revisionRef.current = snapshot.revision
          setAssembly(snapshot.assembly)
        })
        .catch(error => {
          if (cancelled) return
          if (error instanceof RevisionConflictError) {
            pendingSyncRef.current = null
            if (error.current) {
              applyServerSnapshot(error.current, true)
              showSyncNotice(`SYNCED REV ${error.current.revision} FROM AGENT`)
            } else {
              void getCurrentDesign().then(latest => {
                if (cancelled) return
                applyServerSnapshot(latest, true)
                showSyncNotice(`SYNCED REV ${latest.revision} FROM AGENT`)
              }).catch(() => undefined)
            }
            return
          }
          void previewAssembly(payload.config, payload.mode, payload.clip)
            .then(snapshot => { if (!cancelled) setAssembly(snapshot.assembly) })
            .catch(() => undefined)
        })
        .finally(() => {
          syncInFlightRef.current = false
          const queued = pendingSyncRef.current
          if (!cancelled && queued) {
            pendingSyncRef.current = null
            flush(queued)
          }
        })
    }
    const timer = window.setTimeout(() => { flush({ config, mode, clip }) }, 350)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [config, mode, clip])

  const run = async () => { setBusy(true); setResult(undefined); setTask({ ...emptyTask, status: 'queued', message: 'Submitting case' }); try { const id = await startSimulation(config); setTask({ ...emptyTask, task_id: id, status: 'queued', message: 'Queued on worker' }) } catch (error) { setBusy(false); setTask({ ...emptyTask, status: 'failed', message: error instanceof Error ? error.message : 'Unable to reach API', error: error instanceof Error ? error.message : undefined }) } }
  const saveSnapshot = () => { if (result) setSnapshots(current => [...current, { result, config: structuredClone(config), created_at: new Date().toISOString() }]) }
  const reset = () => { userEditedRef.current = true; setConfig(defaultConfig); setResult(undefined); setTask(emptyTask); setMode('layout'); setClip(0) }
  const tempDelta = useMemo(() => result ? result.summary.gpu_max_c - result.summary.cpu_max_c : 0, [result])
  const engineLabel = healthError ? 'ENGINE OFFLINE' : !health ? 'CHECKING ENGINE' : health.status !== 'ok' ? 'ENGINE DEGRADED' : health.demo_mode ? 'DEMO MODE' : 'ENGINE READY'
  const engineClass = healthError || (health && health.status !== 'ok') ? 'connection invalid' : health?.demo_mode ? 'connection warn' : 'connection'

  const collisionDetail = useMemo(() => {
    if (!assembly || assembly.valid || assembly.issues.length === 0) return ''
    return assembly.issues
      .slice(0, 2)
      .map(issue => issue.parts ? `${issue.parts.join(' × ')}${issue.volume_mm3 ? ` (${issue.volume_mm3.toFixed(1)} mm³)` : ''}` : issue.message)
      .join(' · ')
  }, [assembly])

  return <div className="app-shell"><header className="topbar"><div className="brand"><div className="brand-mark"><Cpu size={18} /></div><div><strong>RIG<span>STUDIO</span></strong><small>S300 PRO THERMAL WORKBENCH</small></div></div><div className="topbar-meta">{syncNotice && <span className="connection warn" role="status">{syncNotice}</span>}<span className={engineClass}><span className="live-dot" /> {engineLabel}</span><span className={`assembly-indicator ${assembly?.valid === false ? 'invalid' : ''}`}><span className="status-dot" /> {assembly ? (assembly.valid ? `ASSEMBLY VALID · ${assembly.kernel}` : `${assembly.issues.length} COLLISION${assembly.issues.length === 1 ? '' : 'S'}`) : 'CHECKING ASSEMBLY'}</span><span className="separator" /><span>CASE / S300-PRO-A4</span><button className="help-btn"><CircleHelp size={16} /></button></div></header><main className="workspace"><ControlPanel config={config} onChange={handleConfigChange} /><section className="main-stage"><div className="stage-toolbar"><div className="view-tabs"><button className={mode === 'layout' ? 'active' : ''} onClick={() => handleModeChange('layout')}><Box size={15} /> LAYOUT</button><button className={mode === 'cfd' ? 'active' : ''} onClick={() => handleModeChange('cfd')}><Wind size={15} /> CFD FIELD</button></div><div className="stage-actions"><button onClick={reset} title="Reset model"><RotateCcw size={15} /></button><button title="Save configuration"><Save size={15} /></button></div></div><SceneView config={config} result={result} mode={mode} clip={clip} /><div className="clip-control"><Scissors size={15} /><span>CLIP X</span><input type="range" min="0" max="1" step=".01" value={clip} onChange={e => handleClipChange(Number(e.target.value))} /><b>{Math.round(clip * 100)}%</b></div><div className="colorbar"><span>{result?.streamlines.temperature_range_c?.[1]?.toFixed(0) ?? 90}°</span><div /><span>{result?.streamlines.temperature_range_c?.[0]?.toFixed(0) ?? 25}°</span></div><ResultPanel result={result} task={task} snapshots={snapshots} onSnapshot={saveSnapshot} /><button className="run-button" disabled={!canRun || assembly?.valid === false} onClick={run}>{busy ? <><Sparkles className="spin" size={17} /> SOLVING CASE</> : assembly?.valid === false ? <><Box size={17} /> FIX ASSEMBLY COLLISIONS{collisionDetail ? ` — ${collisionDetail}` : ''}</> : !engineOnline ? <><Box size={17} /> {engineLabel}</> : <><Play size={17} fill="currentColor" /> RUN STEADY-STATE SIMULATION</>}</button>{snapshots.length > 0 && <div className="snapshot-strip"><span>SNAPSHOTS</span>{snapshots.map((item, index) => <div key={index}>S{String(index + 1).padStart(2, '0')} <b>{item.result.summary.cpu_max_c.toFixed(1)}° / {item.result.summary.gpu_max_c.toFixed(1)}°</b><small>{item.config.thermal.cpu_watts}/{item.config.thermal.gpu_watts}W · {item.config.chassis.length_mm}×{item.config.chassis.width_mm}×{item.config.chassis.height_mm}</small></div>)}<span className="delta">Δ GPU-CPU {tempDelta.toFixed(1)}°C</span></div>}</section></main><footer className="footer"><span><Layers size={13} /> MESH REFINEMENT L{config.refinement_level}</span><span><SlidersHorizontal size={13} /> {config.chassis.length_mm} × {config.chassis.width_mm} × {config.chassis.height_mm} mm</span><span>RIGSTUDIO / OPENFOAM k-ω SST / buoyantSimpleFoam{health?.openfoam_memory_limit ? ` · MEM CAP ${health.openfoam_memory_limit}` : ''}{health?.git_commit ? ` · ${health.git_commit}` : ''}</span></footer></div>
}
