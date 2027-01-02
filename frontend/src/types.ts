export type Direction = 'exhaust' | 'intake'
export interface Vec3 { x: number; y: number; z: number }
export interface FanConfig { rpm: number; direction: Direction; enabled: boolean }
export interface SimulationRequest {
  chassis: { preset: string; length_mm: number; width_mm: number; height_mm: number; side_panel_open_area: number; cpu_duct: boolean }
  thermal: { cpu_watts: number; gpu_watts: number; psu_watts: number; ambient_c: number }
  hardware: {
    cpu_name: string; gpu_name: string; gpu_length_mm: number; gpu_width_mm: number; gpu_height_mm: number
    psu_name: string; psu_length_mm: number; psu_width_mm: number; psu_height_mm: number
    cpu_position_mm: Vec3; gpu_position_mm: Vec3; psu_position_mm: Vec3
    cpu_fan_rpm: number; top_fans: FanConfig[]; bottom_fans: FanConfig[]
  }
  max_steps: number; refinement_level: number; convergence_profile?: 'standard' | 'high'
}
export interface ResidualPoint { step: number; continuity: number; temperature: number; velocity: number }
export interface Summary {
  cpu_avg_c: number
  cpu_max_c: number
  gpu_avg_c: number
  gpu_max_c: number
  enclosure_avg_c: number
  mean_speed_mps: number
  solver: string
  result_kind?: 'openfoam_real' | 'synthetic_demo'
  case_dir: string
  mesh_mode?: string | null
  mesh_cells?: number | null
  mpi_ranks?: number | null
  iterations?: number | null
  converged?: boolean | null
  mass_balance_err?: number | null
  energy_balance_err?: number | null
  temperature_unit?: 'C'
  speed_unit?: 'm/s'
}
export interface IsoSurface { level_c: number; vertices: number[][]; units: string }
export interface StreamlinePayload { lines: number[][][]; temperature_range_c: number[]; isosurfaces: IsoSurface[]; units: string }
export interface Result { summary: Summary; streamlines: StreamlinePayload }
export interface TaskStatus { task_id: string; status: 'queued'|'running'|'succeeded'|'failed'; stage?: string | null; progress: number; message: string; residuals: ResidualPoint[]; result?: Result; error?: string }
export interface Snapshot { result: Result; config: SimulationRequest; created_at: string }
export interface AssemblyIssue { kind: 'containment'|'intersection'; part?: string; parts?: string[]; axis?: string; volume_mm3?: number; depth_mm?: number[]; message: string }
export interface AssemblyReport { valid: boolean; kernel: string; requested_kernel: string; tolerance_mm: number; clearance_requirement_mm: number; checked_parts: string[]; issues: AssemblyIssue[] }
export interface AgentViewState { mode: 'layout' | 'cfd'; clip: number; camera?: Record<string, unknown> }
export interface AgentSnapshot {
  snapshot_id?: string
  revision: number
  created_at?: string
  source?: 'current' | 'preview'
  scheme: SimulationRequest
  view?: AgentViewState
  assembly: AssemblyReport
}
export interface RevisionConflictPayload {
  message: string
  current_revision: number
  expected_revision: number
  current?: AgentSnapshot | null
}
export interface HealthStatus {
  status: 'ok' | 'degraded'
  service?: string
  mode: string
  demo_mode: boolean
  mesh_mode: string
  collision_kernel: string
  requested_collision_kernel: string
  smlib_ready: boolean
  openfoam_ready: boolean
  openfoam_memory_limit?: string | null
  openfoam_cpuset?: string | null
  max_concurrent_solves?: number
  auth_mode?: string
  git_commit?: string | null
}
