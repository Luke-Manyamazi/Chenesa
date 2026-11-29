import { createClient } from './supabase/client'

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:8000'

async function authFetch(path: string, options: RequestInit = {}) {
  const supabase = createClient()
  const { data: { session } } = await supabase.auth.getSession()
  const token = session?.access_token ?? ''

  const res = await fetch(`${BACKEND_URL}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${token}`,
      ...options.headers,
    },
  })

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Request failed')
  }

  return res.json()
}

async function publicFetch(path: string) {
  const res = await fetch(`${BACKEND_URL}${path}`)
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail ?? 'Request failed')
  }
  return res.json()
}

export const api = {
  getAccounts: ()                              => authFetch('/accounts'),
  deleteAccount: (id: string)                  => authFetch(`/accounts/${id}`, { method: 'DELETE' }),
  toggleAccount: (id: string, enabled: boolean)=> authFetch(`/accounts/${id}`, { method: 'PATCH', body: JSON.stringify({ enabled }) }),
  connectImap: (data: { email: string; app_password: string; imap_host?: string; imap_port?: number }) =>
    authFetch('/accounts/imap', { method: 'POST', body: JSON.stringify(data) }),
  getGmailUrl: ()                              => authFetch('/auth/gmail/url'),
  getMicrosoftUrl: ()                          => authFetch('/auth/microsoft/url'),
  getMicrosoftAdminConsentUrl: ()              => publicFetch('/auth/microsoft/admin-consent-url'),
  detectImap: (email: string)                  => authFetch(`/accounts/imap/detect?email=${encodeURIComponent(email)}`),

  triggerRun: (account_id: string, cleanup_mode: string = 'aggressive') =>
    authFetch('/runs', { method: 'POST', body: JSON.stringify({ account_id, cleanup_mode }) }),
  getRuns: ()                                  => authFetch('/runs'),
  getRunDetail: (id: string)                   => authFetch(`/runs/${id}`),

  getKeepRules: ()                             => authFetch('/settings/keep-rules'),
  addKeepRule:  (keyword: string, match_field: string) =>
    authFetch('/settings/keep-rules', { method: 'POST', body: JSON.stringify({ keyword, match_field }) }),
  deleteKeepRule: (id: string)                 => authFetch(`/settings/keep-rules/${id}`, { method: 'DELETE' }),

  getProfilePrefs: ()                          => authFetch('/settings/profile'),
  // Returns { old_read_days, subscription_plan, auto_clean_*, entitlements }
  updateProfilePrefs: (prefs: { old_read_days?: number; auto_clean_enabled?: boolean; auto_clean_mode?: string }) =>
    authFetch('/settings/profile', { method: 'PATCH', body: JSON.stringify(prefs) }),

  joinWaitlist: (email: string) =>
    authFetch('/waitlist', { method: 'POST', body: JSON.stringify({ email }) }),

  triggerAnalysis: (account_id: string) =>
    authFetch('/analysis/trigger', { method: 'POST', body: JSON.stringify({ account_id }) }),
  getLatestAnalysis: (account_id: string) =>
    authFetch(`/analysis/latest?account_id=${encodeURIComponent(account_id)}`),

  undoRun: (run_id: string) =>
    authFetch(`/runs/${run_id}/undo`, { method: 'POST' }),

  deleteMyAccount: () => authFetch('/settings/me', { method: 'DELETE' }),

  // Billing
  billingOptions: (country?: string) => publicFetch(`/billing/options${country ? `?country=${country}` : ''}`),
  checkoutBilling: (body: { plan: string; provider: 'payfast' | 'paynow'; period?: 'monthly' | 'annual';
                            method?: 'ecocash' | 'onemoney' | 'card'; phone?: string }) =>
    authFetch('/billing/checkout', { method: 'POST', body: JSON.stringify(body) }),
  paymentStatus: (id: string) => authFetch(`/billing/payments/${id}`),
  getSubscription: () => authFetch('/billing/subscription'),
  cancelSubscription: () => authFetch('/billing/cancel', { method: 'POST' }),

  // Team
  getTeam: ()                    => authFetch('/team'),
  inviteMember: (email: string)  => authFetch('/team/invite', { method: 'POST', body: JSON.stringify({ email }) }),
  acceptInvite: (id: string)     => authFetch(`/team/accept/${id}`, { method: 'POST' }),
  removeMember: (id: string)     => authFetch(`/team/members/${id}`, { method: 'DELETE' }),
  leaveTeam: ()                  => authFetch('/team/leave', { method: 'POST' }),
  renameTeam: (name: string)     => authFetch('/team', { method: 'PATCH', body: JSON.stringify({ name }) }),

  // Admin
  adminOverview: ()                             => authFetch('/admin/overview'),
  adminUsers:    ()                             => authFetch('/admin/users'),
  adminSetPlan:  (user_id: string, plan: string, days?: number) =>
    authFetch(`/admin/users/${user_id}/plan`, { method: 'PATCH', body: JSON.stringify({ plan, days }) }),
  adminWaitlist: ()                             => authFetch('/admin/waitlist'),
  adminRuns:     ()                             => authFetch('/admin/runs'),
}
