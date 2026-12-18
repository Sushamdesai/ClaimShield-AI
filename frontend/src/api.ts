import { useQuery } from '@tanstack/react-query'

export type Role = 'manager' | 'adjuster' | 'investigator' | 'customer'
export interface User {
  id: string
  name: string
  email: string
  role: Role
  demo?: boolean
}
export interface Session {
  user: User
  access_token: string
}
export const levels = ['Low', 'Medium', 'High', 'Critical'] as const
export type Level = (typeof levels)[number]
export interface Claim {
  id: string
  claim_title?: string
  claimant: string
  customer_id: string
  phone: string
  address: string
  vehicle: string
  repair_shop: string
  incident_type: string
  location: string
  amount: number
  description: string
  injury: boolean
  status: string
  level: Level | null
  score: number | null
  recommendation: string | null
  created_at: string
  updated_at: string
  assigned_to?: string
}
export interface Agent {
  name: string
  evidence: string[]
  reasoning: string
  confidence: number
  recommendation: string
}
export interface Analysis {
  summary: string
  score: number
  level: Level
  recommendation: string
  iterations: number
  agents: Agent[]
  signals: string[]
  indicators?: { label: string; points: number; evidence: string }[]
  artifacts?: {
    id: string
    kind: string
    text: string
    ready: boolean
    method: string
    confidence: number
    severity: string
    observations: string[]
  }[]
  reviews?: { iteration: number; action: string; issues: string[]; final_audit?: string }[]
}
export interface Evidence {
  id: string
  name: string
  mime: string
  size: number
}
export interface AnalysisProgressEvent {
  id: string
  created_at: string
  agent: string | null
  state: 'info' | 'started' | 'completed' | 'failed'
  message: string
}
export interface AnalysisProgress {
  status: 'idle' | 'running' | 'completed' | 'failed'
  current_agent: string | null
  failed_agent: string | null
  completed_agents: string[]
  events: AnalysisProgressEvent[]
}
export interface Note {
  id: string
  author: string
  body: string
  created_at: string
}
export interface Event {
  report_id?: string
  id: string
  actor: string
  action: string
  detail: string
  created_at: string
}
export interface Detail extends Claim {
  analysis: Analysis | null
  notes: Note[]
  history: Event[]
  evidence: Evidence[]
}
export interface Activity {
  date: string
  submitted: number
  closed: number
}
export interface Dashboard {
  open_claims: number
  closed_claims: number
  fraud_alerts: number
  investigation_queue: number
  total_claims: number
  total_analyzed: number
  unknown: number
  activity: Activity[]
  risk_levels: Record<Level, number>
}
export interface GraphNode {
  id: string
  label: string
  type: string
  metadata?: Record<string, string | number | boolean | string[] | null>
}
export interface FraudRing {
  id: string
  member_count: number
  claim_count: number
  total_exposure: number
  avg_fraud_score: number | null
  severity: string
  customers: { id: string; name: string }[]
  claims: string[]
  shared_indicators: { type: string; value: string }[]
  related_repair_shops: string[]
}
export interface GraphStats {
  claim_count: number
  displayed_claim_count: number
  customer_count: number
  node_count: number
  edge_count: number
  ring_count: number
}
export interface Graph {
  engine?: string
  stats?: GraphStats
  truncated?: boolean
  nodes: GraphNode[]
  edges: { source: string; target: string; label: string }[]
  fraud_rings?: FraudRing[]
}
const key = 'claimshield.session'
export function getSession(): Session | null {
  try {
    const session = JSON.parse(sessionStorage.getItem(key) || 'null')
    return session?.access_token && session?.user?.id ? session : null
  } catch {
    return null
  }
}
export function setSession(value: Session | null) {
  if (value) sessionStorage.setItem(key, JSON.stringify(value))
  else sessionStorage.removeItem(key)
  window.dispatchEvent(new Event('claimshield.session'))
}
export async function request(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers)
  const session = getSession()
  if (session) headers.set('Authorization', 'Bearer ' + session.access_token)
  if (
    init.body &&
    !(init.body instanceof FormData) &&
    !(typeof Blob !== 'undefined' && init.body instanceof Blob)
  )
    headers.set('Content-Type', 'application/json')
  const res = await fetch('/api' + path, { ...init, headers })
  if (!res.ok) {
    if (res.status === 401 && session && getSession()?.access_token === session.access_token)
      setSession(null)
    const detail = (await res.json().catch(() => ({}))).detail
    const message = Array.isArray(detail)
      ? detail
          .map(
            (d: { loc?: string[]; msg?: string }) =>
              (d.loc?.slice(1).join(' ') || 'Input') + ' — ' + d.msg,
          )
          .join('. ')
      : detail
    throw new Error(
      typeof message === 'string' ? message : 'Request failed (' + res.status + '). Please retry.',
    )
  }
  return res
}
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  return (await request(path, init)).json()
}
export function post<T>(path: string, body?: unknown) {
  return api<T>(path, {
    method: 'POST',
    ...(body === undefined ? {} : { body: body instanceof FormData ? body : JSON.stringify(body) }),
  })
}
export function useGet<T>(path: string, enabled = true) {
  return useQuery({ queryKey: [path], queryFn: () => api<T>(path), enabled })
}
export type ClaimPage = { rows: Claim[]; total: number }
export function useClaims(params: URLSearchParams, endpoint = '/claims') {
  const path = endpoint + '?' + params
  return useQuery({
    queryKey: [path],
    queryFn: async (): Promise<ClaimPage> => {
      const response = await request(path)
      const rows: Claim[] = await response.json()
      return { rows, total: Number(response.headers.get('X-Total-Count') ?? rows.length) }
    },
  })
}
export const text = (s: string | null | undefined) =>
  (s || '').replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())
export const money = (n: number) =>
  n.toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 })
export const number = (n: number) => n.toLocaleString('en-US')
export const shortDate = (s?: string) =>
  s && !Number.isNaN(Date.parse(s))
    ? new Date(s).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
    : '—'
export const stamp = (s: string) =>
  new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(s) ? s : s + 'Z').toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
export const roleName = (r: Role) => (r === 'adjuster' ? 'Claims adjuster' : text(r))
