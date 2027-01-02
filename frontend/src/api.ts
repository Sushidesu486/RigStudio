import type { AgentSnapshot, HealthStatus, Result, SimulationRequest, TaskStatus } from './types'

const base = import.meta.env.VITE_API_BASE_URL ?? ''

export async function getHealth(): Promise<HealthStatus> {
  const response = await fetch(`${base}/api/health`)
  if (!response.ok) throw new Error(await response.text())
  return await response.json() as HealthStatus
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

export async function syncCurrentDesign(request: SimulationRequest, mode: 'layout' | 'cfd', clip: number): Promise<AgentSnapshot> {
  const response = await fetch(`${base}/api/agent/current`, {
    method: 'PUT',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ request, view: { mode, clip } }),
  })
  if (!response.ok) throw new Error(await response.text())
  return await response.json() as AgentSnapshot
}
