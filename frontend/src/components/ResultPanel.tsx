import { Activity, ArrowDownRight, Gauge, Thermometer } from 'lucide-react'
import type { Result, Snapshot, TaskStatus } from '../types'

function formatBalanceError(value: number): string {
  const pct = Math.abs(value) <= 1 ? value * 100 : value
  return `${pct.toFixed(1)}%`
}

export function ResultPanel({ result, task, snapshots, onSnapshot }: { result?: Result; task: TaskStatus; snapshots: Snapshot[]; onSnapshot: () => void }) {
  const summary = result?.summary
  const isSynthetic = summary?.result_kind === 'synthetic_demo' || summary?.solver === 'synthetic-demo'
  const fieldTitle = task.status === 'failed'
    ? `Solver error${task.stage ? ` (${task.stage})` : ''}`
    : !summary
      ? 'Waiting for field'
      : isSynthetic
        ? 'Synthetic demo field (NOT OpenFOAM)'
        : summary.converged === false
          ? 'Unconverged field (max steps reached)'
          : 'Converged OpenFOAM field'
  const solverParts = summary
    ? [
        `${summary.solver}${isSynthetic ? ' · DEMO' : ''}`,
        `${summary.mesh_cells?.toLocaleString() ?? '—'} cells`,
        ...(summary.mpi_ranks != null ? [`${summary.mpi_ranks} MPI ranks`] : []),
        `${summary.iterations ?? '—'} iterations`,
        ...(summary.energy_balance_err != null ? [`E-bal ${formatBalanceError(summary.energy_balance_err)}`] : []),
      ]
    : []
  const solverSub = summary ? solverParts.join(' · ') : 'buoyantSimpleFoam'
  const showTelemetryLine = task.residuals.length > 0 || summary?.mpi_ranks != null || summary?.energy_balance_err != null
  return <section className="results-panel"><div className="result-head"><div><span className="eyebrow">SOLVER TELEMETRY</span><h2>{fieldTitle}</h2></div><div className={`status-chip ${task.status}`}><span className="status-dot" />{task.status.toUpperCase()}</div></div><div className="progress-track"><div style={{ width: `${task.progress}%` }} /></div><div className="telemetry-row"><span>{task.error ? `${task.message}: ${task.error}` : task.message}</span><b>{task.progress}%</b></div>{showTelemetryLine && <div className="residual-line"><Activity size={14} />{task.residuals.length > 0 && <><span>Residual T</span><b>{task.residuals[task.residuals.length - 1]?.temperature.toExponential(2)}</b><span>U</span><b>{task.residuals[task.residuals.length - 1]?.velocity.toExponential(2)}</b></>}{summary?.mpi_ranks != null && <><span>MPI</span><b>{summary.mpi_ranks} ranks</b></>}{summary?.energy_balance_err != null && <><span>Energy err</span><b>{formatBalanceError(summary.energy_balance_err)}</b></>}{summary?.mass_balance_err != null && <><span>Mass err</span><b>{formatBalanceError(summary.mass_balance_err)}</b></>}</div>}<div className="result-grid"><Readout icon={<Thermometer />} label="CPU surface" value={summary ? `${summary.cpu_avg_c.toFixed(1)}°C` : '—'} sub={summary ? `peak ${summary.cpu_max_c.toFixed(1)}°C` : 'run a solve'} hot /><Readout icon={<Gauge />} label="GPU surface" value={summary ? `${summary.gpu_avg_c.toFixed(1)}°C` : '—'} sub={summary ? `peak ${summary.gpu_max_c.toFixed(1)}°C` : 'run a solve'} /><Readout icon={<WindIcon />} label="Mean flow" value={summary ? `${summary.mean_speed_mps.toFixed(2)} m/s` : '—'} sub={solverSub} /><Readout icon={<ArrowDownRight />} label="Snapshots" value={`${snapshots.length}`} sub="saved scenarios" /></div><button className="snapshot-btn" disabled={!result} onClick={onSnapshot}>SAVE CURRENT SNAPSHOT</button></section>
}
function Readout({ icon, label, value, sub, hot }: { icon: React.ReactNode; label: string; value: string; sub: string; hot?: boolean }) { return <div className="readout"><div className={`readout-icon ${hot ? 'hot' : ''}`}>{icon}</div><div><span>{label}</span><strong>{value}</strong><small>{sub}</small></div></div> }
function WindIcon() { return <span className="wind-glyph">↝</span> }
