import { useEffect, useMemo, useState } from 'react'
import { Box, CircleHelp, Cpu, Layers, Play, RotateCcw, Save, Scissors, SlidersHorizontal, Sparkles, Wind } from 'lucide-react'
import { getHealth, getTask, previewAssembly, startSimulation, syncCurrentDesign } from './api'
import { ControlPanel } from './components/ControlPanel'
import { ResultPanel } from './components/ResultPanel'
import { SceneView } from './components/SceneView'
import type { AssemblyReport, HealthStatus, Result, SimulationRequest, Snapshot, TaskStatus } from './types'
import './styles.css'

const defaultConfig: SimulationRequest = { chassis: { preset: 'Shiny Snake S300 Pro (top dual exhaust)', length_mm: 310, width_mm: 134, height_mm: 205, side_panel_open_area: .42, cpu_duct: true }, thermal: { cpu_watts: 85, gpu_watts: 160, psu_watts: 45, ambient_c: 25 }, hardware: { cpu_name: 'AXP90-X53', gpu_name: 'Palit GeForce RTX 4060 Ti Dual OC 8GB', gpu_length_mm: 249.9, gpu_width_mm: 123.5, gpu_height_mm: 40.1, psu_name: 'SFX-L 600W', psu_length_mm: 125, psu_width_mm: 100, psu_height_mm: 63, cpu_position_mm: { x: 155, y: 10, z: 78 }, gpu_position_mm: { x: 3, y: 70, z: 35 }, psu_position_mm: { x: 5, y: 2, z: 85 }, cpu_fan_rpm: 1800, top_fans: [{ rpm: 1600, direction: 'exhaust', enabled: true }, { rpm: 1600, direction: 'exhaust', enabled: true }], bottom_fans: [{ rpm: 1200, direction: 'intake', enabled: true }] }, max_steps: 5000, refinement_level: 2, convergence_profile: 'standard' }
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
    if (!task.task_id || (task.status !== 'queued' && task.status !== 'running')) return
    const timer = window.setInterval(async () => { try { const next = await getTask(task.task_id); setTask(next); if (next.result) { setResult(next.result); setMode('cfd') } if (next.status === 'succeeded' || next.status === 'failed') { setBusy(false); window.clearInterval(timer) } } catch (error) { setTask(prev => ({ ...prev, status: 'failed', message: error instanceof Error ? error.message : 'Network error' })); setBusy(false); window.clearInterval(timer) } }, 700)
    return () => window.clearInterval(timer)
  }, [task.task_id, task.status])

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void syncCurrentDesign(config, mode, clip)
        .then(snapshot => setAssembly(snapshot.assembly))
        .catch(() => previewAssembly(config, mode, clip).then(snapshot => setAssembly(snapshot.assembly)).catch(() => undefined))
    }, 350)
    return () => window.clearTimeout(timer)
  }, [config, mode, clip])

  const run = async () => { setBusy(true); setResult(undefined); setTask({ ...emptyTask, status: 'queued', message: 'Submitting case' }); try { const id = await startSimulation(config); setTask({ ...emptyTask, task_id: id, status: 'queued', message: 'Queued on worker' }) } catch (error) { setBusy(false); setTask({ ...emptyTask, status: 'failed', message: error instanceof Error ? error.message : 'Unable to reach API', error: error instanceof Error ? error.message : undefined }) } }
  const saveSnapshot = () => { if (result) setSnapshots(current => [...current, { result, config: structuredClone(config), created_at: new Date().toISOString() }]) }
  const reset = () => { setConfig(defaultConfig); setResult(undefined); setTask(emptyTask); setMode('layout'); setClip(0) }
  const tempDelta = useMemo(() => result ? result.summary.gpu_max_c - result.summary.cpu_max_c : 0, [result])
  const engineLabel = healthError ? 'ENGINE OFFLINE' : !health ? 'CHECKING ENGINE' : health.status !== 'ok' ? 'ENGINE DEGRADED' : health.demo_mode ? 'DEMO MODE' : 'ENGINE READY'
  const engineClass = healthError || (health && health.status !== 'ok') ? 'connection invalid' : health?.demo_mode ? 'connection warn' : 'connection'

  return <div className="app-shell"><header className="topbar"><div className="brand"><div className="brand-mark"><Cpu size={18} /></div><div><strong>RIG<span>STUDIO</span></strong><small>S300 PRO THERMAL WORKBENCH</small></div></div><div className="topbar-meta"><span className={engineClass}><span className="live-dot" /> {engineLabel}</span><span className={`assembly-indicator ${assembly?.valid === false ? 'invalid' : ''}`}><span className="status-dot" /> {assembly ? (assembly.valid ? `ASSEMBLY VALID · ${assembly.kernel}` : `${assembly.issues.length} COLLISION${assembly.issues.length === 1 ? '' : 'S'}`) : 'CHECKING ASSEMBLY'}</span><span className="separator" /><span>CASE / S300-PRO-A4</span><button className="help-btn"><CircleHelp size={16} /></button></div></header><main className="workspace"><ControlPanel config={config} onChange={setConfig} /><section className="main-stage"><div className="stage-toolbar"><div className="view-tabs"><button className={mode === 'layout' ? 'active' : ''} onClick={() => setMode('layout')}><Box size={15} /> LAYOUT</button><button className={mode === 'cfd' ? 'active' : ''} onClick={() => setMode('cfd')}><Wind size={15} /> CFD FIELD</button></div><div className="stage-actions"><button onClick={reset} title="Reset model"><RotateCcw size={15} /></button><button title="Save configuration"><Save size={15} /></button></div></div><SceneView config={config} result={result} mode={mode} clip={clip} /><div className="clip-control"><Scissors size={15} /><span>CLIP X</span><input type="range" min="0" max="1" step=".01" value={clip} onChange={e => setClip(Number(e.target.value))} /><b>{Math.round(clip * 100)}%</b></div><div className="colorbar"><span>{result?.streamlines.temperature_range_c?.[1]?.toFixed(0) ?? 90}°</span><div /><span>{result?.streamlines.temperature_range_c?.[0]?.toFixed(0) ?? 25}°</span></div><ResultPanel result={result} task={task} snapshots={snapshots} onSnapshot={saveSnapshot} /><button className="run-button" disabled={!canRun || assembly?.valid === false} onClick={run}>{busy ? <><Sparkles className="spin" size={17} /> SOLVING CASE</> : assembly?.valid === false ? <><Box size={17} /> FIX ASSEMBLY COLLISIONS</> : !engineOnline ? <><Box size={17} /> {engineLabel}</> : <><Play size={17} fill="currentColor" /> RUN STEADY-STATE SIMULATION</>}</button>{snapshots.length > 0 && <div className="snapshot-strip"><span>SNAPSHOTS</span>{snapshots.map((item, index) => <div key={index}>S{String(index + 1).padStart(2, '0')} <b>{item.result.summary.cpu_max_c.toFixed(1)}° / {item.result.summary.gpu_max_c.toFixed(1)}°</b><small>{item.config.thermal.cpu_watts}/{item.config.thermal.gpu_watts}W · {item.config.chassis.length_mm}×{item.config.chassis.width_mm}×{item.config.chassis.height_mm}</small></div>)}<span className="delta">Δ GPU-CPU {tempDelta.toFixed(1)}°C</span></div>}</section></main><footer className="footer"><span><Layers size={13} /> MESH REFINEMENT L{config.refinement_level}</span><span><SlidersHorizontal size={13} /> {config.chassis.length_mm} × {config.chassis.width_mm} × {config.chassis.height_mm} mm</span><span>RIGSTUDIO / OPENFOAM k-ω SST / buoyantSimpleFoam{health?.openfoam_memory_limit ? ` · MEM CAP ${health.openfoam_memory_limit}` : ''}</span></footer></div>
}
