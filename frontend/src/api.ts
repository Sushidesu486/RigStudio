import type { AgentSnapshot, HealthStatus, Result, RevisionConflictPayload, SimulationRequest, TaskStatus } from './types'

const base = import.meta.env.VITE_API_BASE_URL ?? ''

export class RevisionConflictError extends Error {
  readonly currentRevision: number
  readonly expectedRevision: number
  readonly current: AgentSnapshot | null

  constructor(message: string, currentRevision: number, expectedRevision: number, current: AgentSnapshot | null = null) {
    super(message)
    this.name = 'RevisionConflictError'
    this.currentRevision = currentRevision
    this.expectedRevision = expectedRevision
    this.current = current
  }
}

export async function getHealth(): Promise<HealthStatus> {
  const response = await fetch(`${base}/api/health`)
  if (!response.ok) throw new Error(await response.text())
  return await response.json() as HealthStatus
}

export async function getCurrentDesign(): Promise<AgentSnapshot> {
  const response = await fetch(`${base}/api/agent/current`)
  if (!response.ok) throw new Error(await response.text())
  return await response.json() as AgentSnapshot
}

export async function previewAssembly(request: SimulationRequest, mode: 'layout' | 'cfd', clip: number): Promise<AgentSnapshot> {
  const response = await fetch(`${base}/api/agent/preview`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ request, view: { mode, clip } }),
  })
  if (!response.ok) throw new Error(await response.text())
  return await response.json() as AgentSnapshot
}

export async function startSimulation(request: SimulationRequest): Promise<string> {
  const response = await fetch(`${base}/api/simulations`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(request) })
  if (!response.ok) throw new Error(await response.text())
  const data = await response.json() as { task_id: string }
  return data.task_id
}

export async function getTask(taskId: string): Promise<TaskStatus> {
  const response = await fetch(`${base}/api/tasks/${taskId}`)
  if (!response.ok) throw new Error(await response.text())
  return await response.json() as TaskStatus
}

export async function getResult(taskId: string): Promise<Result> {
  const response = await fetch(`${base}/api/tasks/${taskId}/results`)
  if (!response.ok) throw new Error(await response.text())
  return await response.json() as Result
}

export async function syncCurrentDesign(
  request: SimulationRequest,
  mode: 'layout' | 'cfd',
  clip: number,
  expectedRevision?: number | null,
): Promise<AgentSnapshot> {
  const headers: Record<string, string> = { 'content-type': 'application/json' }
  const payload: { request: SimulationRequest; view: { mode: 'layout' | 'cfd'; clip: number }; expected_revision?: number } = {
    request,
    view: { mode, clip },
  }
  if (expectedRevision !== undefined && expectedRevision !== null) {
    headers['If-Match'] = `"${expectedRevision}"`
    payload.expected_revision = expectedRevision
  }
  const response = await fetch(`${base}/api/agent/current`, {
    method: 'PUT',
    headers,
    body: JSON.stringify(payload),
  })
  if (response.status === 409) {
    const data = await response.json().catch(() => ({})) as Partial<RevisionConflictPayload>
    throw new RevisionConflictError(
      data.message ?? 'Design revision conflict',
      data.current_revision ?? 0,
      data.expected_revision ?? (expectedRevision ?? 0),
      data.current ?? null,
    )
  }
  if (!response.ok) throw new Error(await response.text())
  return await response.json() as AgentSnapshot
}
