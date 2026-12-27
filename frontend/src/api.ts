import type { ClaimDetail, ClaimSummary, DashboardMetrics, UserInfo } from './types'

const TOKEN_KEY = 'starr_copilot_token'
const USER_KEY = 'starr_copilot_user'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function getSavedUser(): UserInfo | null {
  const raw = localStorage.getItem(USER_KEY)
  if (!raw) return null
  try {
    return JSON.parse(raw)
  } catch {
    return null
  }
}

export function saveAuth(token: string, user: UserInfo) {
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(USER_KEY, JSON.stringify(user))
}

export function clearAuth() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {})
  const tok = getToken()
  if (tok && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${tok}`)
  }
  if (!(init.body instanceof FormData) && !headers.has('Content-Type') && init.body) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(path, { ...init, headers })
  if (!res.ok) {
    let msg = `Request failed (${res.status})`
    try {
      const err = await res.json()
      msg = err.detail || msg
    } catch {
      // ignore
    }
    throw new Error(msg)
  }
  return res.json()
}

export const api = {
  login: (username: string, password: string) =>
    req<{ access_token: string; user: UserInfo }>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  me: () => req<UserInfo>('/api/auth/me'),
  dashboard: () => req<DashboardMetrics>('/api/dashboard/metrics'),
  listClaims: (params: Record<string, string | number | undefined>) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && String(v).trim() !== '') q.set(k, String(v))
    })
    return req<{ items: ClaimSummary[]; total: number; page: number; page_size: number; pages: number }>(
      `/api/claims?${q.toString()}`
    )
  },
  getClaim: (claimId: string) => req<ClaimDetail>(`/api/claims/${encodeURIComponent(claimId)}`),
  uploadClaim: (formData: FormData) =>
    req<ClaimSummary>('/api/claims/upload', { method: 'POST', body: formData }),
  submitDecision: (
    claimId: string,
    body: { action: 'approve' | 'override_decision' | 'override_amount'; decision?: string; payable_amount?: number; reason: string }
  ) =>
    req<ClaimDetail>(`/api/claims/${encodeURIComponent(claimId)}/decision`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  correctField: (
    claimId: string,
    body: { field_name: string; new_value: string; reason: string; recalculate?: boolean }
  ) =>
    req<ClaimDetail>(`/api/claims/${encodeURIComponent(claimId)}/fields`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  updateNetwork: (claimId: string, body: { network: boolean; reason: string; recalculate?: boolean }) =>
    req<ClaimDetail>(`/api/claims/${encodeURIComponent(claimId)}/network`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  recalculate: (claimId: string) =>
    req<ClaimDetail>(`/api/claims/${encodeURIComponent(claimId)}/recalculate`, { method: 'POST' }),
  soapSync: (claimId: string, force_reconcile = false) =>
    req<{ status: string; request_id?: string; remote?: any; error?: string }>(
      `/api/claims/${encodeURIComponent(claimId)}/soap-sync`,
      { method: 'POST', body: JSON.stringify({ force_reconcile }) }
    ),
  chat: (claimId: string, question: string) =>
    req<{ claim_id: string; question: string; answer: string; citations: any[]; mode: string }>(
      `/api/claims/${encodeURIComponent(claimId)}/chat`,
      { method: 'POST', body: JSON.stringify({ question }) }
    ),
  listPolicies: () => req<any>('/api/policies'),
  listAudit: (claimId?: string) =>
    req<{ items: any[]; total: number }>(`/api/audit${claimId ? `?claim_id=${encodeURIComponent(claimId)}` : ''}`),
}

export function formatINR(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '—'
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(val)
}
