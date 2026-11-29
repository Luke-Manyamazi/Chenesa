// Mirrors backend/app/plans.py — the backend is the source of truth.
export type PlanKey = 'free' | 'pro' | 'business'

export const PLANS: Record<PlanKey, {
  name: string; usdMonthly: number; usdAnnual: number; monthlyEmails: number
  maxAccounts: number; ai: boolean; autoClean: boolean; teamSeats: number
}> = {
  free:     { name: 'Free',     usdMonthly: 0,  usdAnnual: 0,   monthlyEmails: 1_000,   maxAccounts: 1,  ai: false, autoClean: false, teamSeats: 1 },
  pro:      { name: 'Pro',      usdMonthly: 5,  usdAnnual: 50,  monthlyEmails: 25_000,  maxAccounts: 3,  ai: true,  autoClean: true,  teamSeats: 1 },
  business: { name: 'Business', usdMonthly: 15, usdAnnual: 150, monthlyEmails: 100_000, maxAccounts: 20, ai: true,  autoClean: true,  teamSeats: 5 },
}

export const PLAN_FEATURES: Record<PlanKey, string[]> = {
  free: [
    '1,000 emails cleaned a month',
    '1 mailbox',
    'Rules-based cleanup',
    'Storage analyser',
    'Undo any clean',
  ],
  pro: [
    '25,000 emails a month',
    '3 mailboxes',
    'AI Smart Cleanup',
    'Automatic cleaning every 6 hours',
    'Keep rules and full history',
  ],
  business: [
    '100,000 emails a month',
    '20 mailboxes',
    'Team of 5 with usage view',
    'Up to 10,000 emails per clean',
    'Everything in Pro',
  ],
}

export const PLAN_BADGE: Record<string, string> = {
  free:     'bg-slate-700/60 text-slate-300 border-slate-600/40',
  pro:      'bg-primary-500/15 text-primary-300 border-primary-500/20',
  business: 'bg-amber-500/15 text-amber-400 border-amber-500/20',
}

export type Entitlements = {
  plan: PlanKey; plan_name: string; source: 'own' | 'team'
  monthly_emails: number; emails_used: number; emails_remaining: number
  max_accounts: number; allow_ai: boolean; auto_clean: boolean; team_seats: number
}
