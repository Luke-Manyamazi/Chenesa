'use client'
import { useState, useEffect, useRef } from 'react'
import { useSearchParams } from 'next/navigation'
import { Trash2, CheckCircle, XCircle, Zap, Mail, Sparkles, Shield } from 'lucide-react'
import { api } from '@/lib/api'
import { getProviderIcon } from '@/lib/constants'
import type { Entitlements } from '@/lib/plans'

type Account    = { id: string; email: string; type: string; enabled: boolean; created_at: string; last_error?: string | null; last_auto_run_at?: string | null }
type RunResult  = { status: 'completed' | 'failed'; emails_fetched: number; emails_deleted: number; emails_kept: number; error_message?: string }
type CleanupMode = 'safe' | 'aggressive' | 'smart'

const PROVIDER_LABEL: Record<string, string> = { gmail: 'Gmail', microsoft: 'Microsoft', imap: 'mail server' }

const STEPS = ['Connecting…', 'Reading your inbox…', 'Sorting with rules…', 'Moving junk safely…', 'Finishing up…']

// ── Cleanup mode config ───────────────────────────────────────────────────────
const MODES: { key: CleanupMode; label: string; icon: React.ReactNode; desc: string }[] = [
  {
    key: 'safe',
    label: 'Safe',
    icon: <Shield size={11} />,
    desc: 'Archive newsletters & social — fully reversible',
  },
  {
    key: 'aggressive',
    label: 'Thorough',
    icon: <Zap size={11} />,
    desc: 'Move junk, spam & old read emails to Trash (recoverable, one-click undo)',
  },
]

// ── Terminal + progress ───────────────────────────────────────────────────────
function RunProgress({ accountEmail, runId, mode, onDone }: {
  accountEmail: string; runId: string; mode: CleanupMode; onDone: (r: RunResult) => void
}) {
  const [stepIdx,  setStepIdx]  = useState(0)
  const [progress, setProgress] = useState(5)
  const [logs,     setLogs]     = useState<{ text: string; color: string }[]>([])
  const termRef  = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const stamp = () => {
      const d = new Date()
      return `[${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}:${String(d.getSeconds()).padStart(2,'0')}]`
    }
    const modeLabel = mode === 'safe' ? 'Safe (archive)' : mode === 'smart' ? 'Smart AI' : 'Thorough (move to Trash)'
    setLogs([{ text: `${stamp()}  Started — mode: ${modeLabel}`, color: 'text-primary-400' }])

    const bar = setInterval(() => {
      setStepIdx(i => {
        const next = Math.min(i + 1, STEPS.length - 1)
        setLogs(p => [...p, { text: `${stamp()}  ${STEPS[next]}`, color: 'text-slate-400' }])
        return next
      })
      setProgress(p => Math.min(p + 17, 88))
    }, 6000)

    const poll = setInterval(async () => {
      try {
        const run = await api.getRunDetail(runId)
        if (run.status !== 'running') {
          clearInterval(bar); clearInterval(poll)
          setProgress(100)
          setLogs(p => [...p,
            run.status === 'completed'
              ? { text: `${stamp()}  ✓ Scanned ${run.emails_fetched.toLocaleString()} · cleaned ${run.emails_deleted.toLocaleString()} · kept ${run.emails_kept.toLocaleString()}`, color: 'text-green-400' }
              : { text: `${stamp()}  ✗ ${run.error_message ?? 'Run failed'}`, color: 'text-red-400' }])
          setTimeout(() => onDone(run), 1000)
        }
      } catch {}
    }, 3000)

    return () => { clearInterval(bar); clearInterval(poll) }
  }, [runId, accountEmail, mode, onDone])

  useEffect(() => {
    if (termRef.current) termRef.current.scrollTop = termRef.current.scrollHeight
  }, [logs])

  return (
    <div className="rounded-2xl border border-primary-500/30 bg-gradient-to-br from-slate-900 to-slate-800 overflow-hidden shadow-xl shadow-primary-900/20">
      <div className="px-5 pt-5 pb-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="relative">
              <span className="text-3xl">{getProviderIcon(accountEmail)}</span>
              <span className="absolute -top-1 -right-1 w-3 h-3 bg-primary-500 rounded-full animate-ping" />
              <span className="absolute -top-1 -right-1 w-3 h-3 bg-primary-500 rounded-full" />
            </div>
            <div>
              <p className="font-semibold text-white">{accountEmail}</p>
              <p className="text-xs text-primary-400 flex items-center gap-1">
                <Zap size={10} className="animate-pulse" /> Cleanup in progress
              </p>
            </div>
          </div>
          <div className="text-right">
            <p className="text-2xl font-bold text-white">{progress}%</p>
            <p className="text-xs text-slate-500">{STEPS[stepIdx]}</p>
          </div>
        </div>
        <div className="h-2 rounded-full bg-slate-700 overflow-hidden">
          <div className="h-2 rounded-full bg-gradient-to-r from-primary-600 to-primary-400 transition-all duration-700 ease-out shadow-lg shadow-primary-500/50"
            style={{ width: `${progress}%` }} />
        </div>
      </div>

      <div className="border-t border-slate-700/50 bg-[#070b12]">
        <div className="flex items-center gap-1.5 px-4 py-2.5 border-b border-slate-800">
          <div className="w-2.5 h-2.5 rounded-full bg-red-500/80" />
          <div className="w-2.5 h-2.5 rounded-full bg-yellow-500/80" />
          <div className="w-2.5 h-2.5 rounded-full bg-green-500/80" />
          <span className="ml-3 text-xs text-slate-500 font-mono">chenesa — inbox recovery</span>
          <div className="ml-auto flex items-center gap-1">
            <div className="w-1.5 h-1.5 rounded-full bg-green-500 animate-pulse" />
            <span className="text-xs text-green-500 font-mono">running</span>
          </div>
        </div>
        <div ref={termRef} className="h-56 overflow-y-auto overflow-x-hidden px-4 py-3 font-mono text-xs leading-5 scroll-smooth space-y-0.5">
          {logs.length === 0 && <span className="text-slate-600 animate-pulse">Initialising…</span>}
          {logs.map((l, i) => <div key={i} className={l.color}>{l.text}</div>)}
          {logs.length > 0 && <span className="text-slate-500 animate-pulse ml-0.5">█</span>}
        </div>
      </div>
    </div>
  )
}

// ── Result card ───────────────────────────────────────────────────────────────
function RunResultCard({ accountEmail, result, onDismiss }: {
  accountEmail: string; result: RunResult; onDismiss: () => void
}) {
  const ok = result.status === 'completed'
  return (
    <div className={`rounded-2xl border p-5 ${ok ? 'border-green-500/30 bg-gradient-to-br from-green-950/40 to-slate-900' : 'border-red-500/30 bg-gradient-to-br from-red-950/40 to-slate-900'}`}>
      <div className="flex items-center gap-3 mb-4">
        <span className="text-3xl">{getProviderIcon(accountEmail)}</span>
        <div className="flex-1">
          <p className="font-semibold text-white">{accountEmail}</p>
          <p className={`text-xs font-medium ${ok ? 'text-green-400' : 'text-red-400'}`}>
            {ok ? '✓ Cleanup complete' : '✗ Run failed'}
          </p>
        </div>
        {ok ? <CheckCircle size={22} className="text-green-400" /> : <XCircle size={22} className="text-red-400" />}
      </div>
      {ok ? (
        <div className="grid grid-cols-2 gap-3 mb-4">
          <div className="rounded-xl bg-slate-800/60 p-3 text-center">
            <p className="text-3xl font-bold text-white">{result.emails_deleted}</p>
            <p className="text-xs text-slate-400 mt-0.5">🗑 cleaned</p>
          </div>
          <div className="rounded-xl bg-slate-800/60 p-3 text-center">
            <p className="text-3xl font-bold text-slate-300">{result.emails_kept}</p>
            <p className="text-xs text-slate-400 mt-0.5">✓ kept</p>
          </div>
        </div>
      ) : (
        <p className="text-xs text-red-400 mb-4 bg-red-950/30 rounded-lg p-3">{result.error_message ?? 'Unknown error'}</p>
      )}
      <button onClick={onDismiss} className="text-xs text-slate-500 hover:text-slate-300 transition-colors">Dismiss →</button>
    </div>
  )
}

// ── Skeleton loader ───────────────────────────────────────────────────────────
function Skeleton() {
  return (
    <div className="space-y-3">
      {[1, 2].map(i => (
        <div key={i} className="rounded-2xl border border-border bg-surface p-4 flex items-center gap-4 animate-pulse">
          <div className="w-10 h-10 rounded-full bg-slate-700" />
          <div className="flex-1 space-y-2">
            <div className="h-3 w-40 bg-slate-700 rounded" />
            <div className="h-2 w-24 bg-slate-800 rounded" />
          </div>
          <div className="h-8 w-20 bg-slate-700 rounded-lg" />
        </div>
      ))}
    </div>
  )
}

// ── Connect another mailbox (IMAP) ───────────────────────────────────────────
const IMAP_GUIDES: { match: string[]; name: string; steps: string; link?: string }[] = [
  { match: ['yahoo.', 'ymail.com', 'rocketmail.com'], name: 'Yahoo',
    steps: 'Yahoo Account Security → Generate app password → choose "Other app" → copy the 16-letter password.',
    link: 'https://help.yahoo.com/kb/SLN15241.html' },
  { match: ['icloud.com', 'me.com', 'mac.com'], name: 'iCloud',
    steps: 'account.apple.com → Sign-In and Security → App-Specific Passwords → create one for Chenesa.',
    link: 'https://support.apple.com/en-us/102654' },
  { match: ['aol.com', 'aim.com'], name: 'AOL',
    steps: 'AOL Account Security → Generate app password → copy it here.' },
  { match: ['gmail.com', 'googlemail.com'], name: 'Gmail',
    steps: 'Turn on 2-Step Verification, then Google Account → Security → App passwords → create one for Chenesa.',
    link: 'https://support.google.com/accounts/answer/185833' },
  { match: ['zoho.'], name: 'Zoho',
    steps: 'Zoho Accounts → Security → App Passwords → generate one, and make sure IMAP access is on in Zoho Mail settings.' },
]

function guideFor(email: string) {
  const domain = email.split('@')[1]?.toLowerCase() ?? ''
  return IMAP_GUIDES.find(g => g.match.some(m => domain.includes(m)))
}

function ImapForm({ onConnected, onError }: { onConnected: () => void; onError: (m: string) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [host, setHost] = useState('')
  const [needHost, setNeedHost] = useState(false)
  const [saving, setSaving] = useState(false)
  const guide = guideFor(email)
  const isMicrosoft = /@(outlook|hotmail|live|msn)\./i.test(email)

  const checkDomain = async () => {
    if (!email.includes('@')) return
    try {
      const d = await api.detectImap(email)
      setNeedHost(!d.imap_host && !d.use_microsoft)
    } catch { /* ignore */ }
  }

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    try {
      await api.connectImap({ email, app_password: password, imap_host: host || undefined })
      setEmail(''); setPassword(''); setHost('')
      onConnected()
    } catch (err: any) { onError(err.message) }
    setSaving(false)
  }

  return (
    <form onSubmit={submit} className="rounded-2xl border border-border bg-surface p-5 space-y-3">
      <p className="font-semibold text-white">Yahoo, iCloud, AOL, Zoho, company mail and others</p>
      <input type="email" required value={email} onChange={e => setEmail(e.target.value)} onBlur={checkDomain}
        placeholder="you@yahoo.com or you@yourcompany.co.za"
        className="w-full rounded-xl bg-slate-900 border border-border px-4 py-2.5 text-sm text-white placeholder-slate-600" />
      {isMicrosoft ? (
        <p className="text-xs text-amber-400">Outlook and Hotmail addresses connect with &quot;Sign in with Microsoft&quot; above.</p>
      ) : (
        <>
          <input type="password" required value={password} onChange={e => setPassword(e.target.value)}
            placeholder="App password"
            className="w-full rounded-xl bg-slate-900 border border-border px-4 py-2.5 text-sm text-white placeholder-slate-600" />
          {needHost && (
            <input value={host} onChange={e => setHost(e.target.value)} placeholder="IMAP server, e.g. mail.yourcompany.co.za"
              className="w-full rounded-xl bg-slate-900 border border-border px-4 py-2.5 text-sm text-white placeholder-slate-600" />
          )}
          <p className="text-xs text-slate-500 leading-relaxed">
            {guide ? <>{guide.name}: {guide.steps} {guide.link && <a href={guide.link} target="_blank" rel="noreferrer" className="text-primary-400 underline">How-to</a>}</>
              : 'Use an app password if your provider offers one. For company mail on cPanel or similar, use your normal mail password and your IMAP server name.'}
          </p>
          <button type="submit" disabled={saving}
            className="px-4 py-2 rounded-xl bg-primary-600 hover:bg-primary-500 text-white text-sm font-semibold disabled:opacity-50">
            {saving ? 'Checking…' : 'Connect'}
          </button>
        </>
      )}
    </form>
  )
}

const OAUTH_ERRORS: Record<string, string> = {
  gmail_cancelled: 'Google sign-in was cancelled.',
  gmail_failed: 'We couldn\'t connect that Gmail account. Please try again.',
  microsoft_cancelled: 'Microsoft sign-in was cancelled.',
  microsoft_failed: 'We couldn\'t connect that Microsoft account. Please try again.',
  microsoft_no_mailbox: 'That Microsoft account has no mailbox.',
  microsoft_admin_required: 'Your organisation needs its Microsoft 365 admin to approve Chenesa once. Send them the approval link below.',
  invalid_state: 'That sign-in link expired. Please start again.',
  plan_limit: 'Your plan\'s mailbox limit is reached. Upgrade to add more.',
}

// ── Main page ─────────────────────────────────────────────────────────────────
export default function AccountsPage() {
  const searchParams   = useSearchParams()
  const connectedEmail = searchParams.get('connected')
  const oauthError     = searchParams.get('error')
  const msAdmin        = searchParams.get('microsoft_admin')

  const [accounts,   setAccounts]   = useState<Account[]>([])
  const [ent,        setEnt]        = useState<Entitlements | null>(null)
  const [loading,    setLoading]    = useState(true)
  const [activeRun,  setActiveRun]  = useState<{ accountId: string; runId: string; email: string; mode: CleanupMode } | null>(null)
  const [runResult,  setRunResult]  = useState<{ email: string; result: RunResult } | null>(null)
  const [modes,      setModes]      = useState<Record<string, CleanupMode>>({})
  const [error,      setError]      = useState('')
  const [adminLink,  setAdminLink]  = useState('')
  const [showImap,   setShowImap]   = useState(false)

  const allowanceUsed = ent !== null && ent.emails_remaining <= 0
  const isPro = !!ent?.allow_ai

  const refreshEnt = async () => {
    try { setEnt((await api.getProfilePrefs()).entitlements) } catch {}
  }

  const load = async () => {
    setLoading(true)
    try {
      const [accs, prefs] = await Promise.all([api.getAccounts(), api.getProfilePrefs()])
      setAccounts(accs)
      setEnt(prefs.entitlements)
    } catch (e: any) { setError(e.message) }
    setLoading(false)
  }

  useEffect(() => { load() }, [])
  useEffect(() => {
    if (oauthError === 'microsoft_admin_required') {
      api.getMicrosoftAdminConsentUrl().then(d => setAdminLink(d.url)).catch(() => {})
    }
  }, [oauthError])

  const getMode = (accountId: string): CleanupMode => modes[accountId] ?? 'safe'

  const handleRun = async (acc: Account) => {
    setError(''); setRunResult(null)
    const mode = getMode(acc.id)
    try {
      const { run_id } = await api.triggerRun(acc.id, mode)
      setActiveRun({ accountId: acc.id, runId: run_id, email: acc.email, mode })
    } catch (e: any) { setError(e.message) }
  }

  const handleRunDone = async (result: RunResult) => {
    const email = activeRun!.email
    setActiveRun(null)
    setRunResult({ email, result })
    refreshEnt()
  }

  const handleDelete = async (id: string) => {
    if (!confirm('Disconnect this mailbox? Your emails stay where they are.')) return
    await api.deleteAccount(id); load()
  }

  const connectOAuth = async (which: 'gmail' | 'microsoft') => {
    try {
      const { url } = which === 'gmail' ? await api.getGmailUrl() : await api.getMicrosoftUrl()
      window.location.href = url
    } catch (e: any) { setError(e.message) }
  }

  const usedPct = ent ? Math.min(100, (ent.emails_used / ent.monthly_emails) * 100) : 0

  return (
    <div className="w-full max-w-5xl space-y-8">
      <div>
        <h1 className="text-2xl font-bold text-white">Mailboxes</h1>
        <p className="text-slate-400 mt-1">Gmail, Outlook, Microsoft 365, Yahoo, iCloud and more. Nothing is ever permanently deleted.</p>
      </div>

      {ent && (
        <div className="rounded-2xl border border-border bg-surface p-4 space-y-2">
          <div className="flex items-center justify-between text-sm">
            <span className="text-slate-300">
              <strong className="text-white">{ent.emails_used.toLocaleString()}</strong> of {ent.monthly_emails.toLocaleString()} emails this month
              <span className="text-slate-500"> · {ent.plan_name}{ent.source === 'team' ? ' (team)' : ''} · {accounts.length}/{ent.max_accounts} mailboxes</span>
            </span>
            {ent.plan !== 'business' && <a href="/upgrade" className="text-xs text-primary-400 hover:text-primary-300">Upgrade →</a>}
          </div>
          <div className="h-1.5 rounded-full bg-slate-800">
            <div className={`h-1.5 rounded-full ${usedPct >= 100 ? 'bg-amber-500' : 'bg-primary-500'}`} style={{ width: `${usedPct}%` }} />
          </div>
        </div>
      )}

      {connectedEmail && (
        <div className="rounded-xl bg-green-900/20 border border-green-700/40 px-4 py-3 text-sm text-green-400 flex items-center gap-2">
          <CheckCircle size={16} /> <strong>{connectedEmail}</strong> connected — ready to clean.
        </div>
      )}
      {msAdmin === 'approved' && (
        <div className="rounded-xl bg-green-900/20 border border-green-700/40 px-4 py-3 text-sm text-green-400">
          Approved for your organisation. Everyone there can now use &quot;Sign in with Microsoft&quot;.
        </div>
      )}
      {oauthError && (
        <div className="rounded-xl bg-red-900/20 border border-red-700/40 px-4 py-3 text-sm text-red-300 space-y-2">
          <p className="flex items-center gap-2"><XCircle size={16} /> {OAUTH_ERRORS[oauthError] ?? 'Sign-in failed. Please try again.'}</p>
          {adminLink && (
            <div className="flex gap-2">
              <input readOnly value={adminLink} className="flex-1 rounded-lg bg-slate-900 border border-border px-3 py-1.5 text-xs text-slate-300" />
              <button onClick={() => navigator.clipboard.writeText(adminLink)} className="px-3 py-1.5 rounded-lg bg-slate-800 text-xs text-white">Copy link</button>
            </div>
          )}
        </div>
      )}

      {error && (
        <div className="rounded-xl bg-red-900/20 border border-red-700/40 px-4 py-3 text-sm text-red-400 flex items-center justify-between gap-2">
          <span className="flex items-center gap-2"><XCircle size={16} /> {error}</span>
          {error.toLowerCase().includes('upgrade') && <a href="/upgrade" className="text-xs text-white underline">See plans</a>}
        </div>
      )}

      {activeRun && (
        <RunProgress accountEmail={activeRun.email} runId={activeRun.runId} mode={activeRun.mode} onDone={handleRunDone} />
      )}
      {runResult && (
        <RunResultCard accountEmail={runResult.email} result={runResult.result} onDismiss={() => setRunResult(null)} />
      )}

      {loading ? <Skeleton /> : accounts.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-700 p-12 text-center">
          <Mail size={32} className="text-slate-600 mx-auto mb-3" />
          <p className="text-slate-400 font-medium mb-1">No mailboxes connected yet</p>
          <p className="text-slate-500 text-sm">Connect one below to get started</p>
        </div>
      ) : (
        <div className="space-y-3">
          {accounts.map(acc => {
            const mode = getMode(acc.id)
            const isRunning = activeRun?.accountId === acc.id
            return (
              <div key={acc.id} className="rounded-2xl border border-border bg-surface hover:border-primary-500/50 transition-all p-4">
                <div className="flex items-center gap-4">
                  <div className="w-11 h-11 rounded-xl bg-slate-700/60 flex items-center justify-center text-2xl">
                    {getProviderIcon(acc.email)}
                  </div>
                  <div className="flex-1 min-w-0">
                    <p className="font-semibold text-white truncate">{acc.email}</p>
                    <p className="text-xs text-slate-500 mt-0.5">
                      {PROVIDER_LABEL[acc.type] ?? acc.type}
                      {acc.last_auto_run_at && ` · auto-cleaned ${new Date(acc.last_auto_run_at).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}`}
                    </p>
                    {acc.last_error && <p className="text-xs text-amber-400 mt-1">Last run: {acc.last_error}</p>}
                    {!allowanceUsed && (
                      <div className="flex flex-wrap items-center gap-1.5 mt-2">
                        <span className="text-xs text-slate-600">Mode:</span>
                        {MODES.map(m => (
                          <button key={m.key} title={m.desc} disabled={isRunning}
                            onClick={() => setModes(prev => ({ ...prev, [acc.id]: m.key }))}
                            className={`flex items-center gap-1 text-xs px-2 py-0.5 rounded-md ${mode === m.key ? 'bg-primary-600/80 text-white' : 'bg-slate-800 text-slate-500 hover:text-slate-300'} disabled:opacity-40`}>
                            {m.icon} {m.label}
                          </button>
                        ))}
                        <button disabled={!isPro || isRunning}
                          title={isPro ? 'AI decides what the rules can\'t' : 'Pro and Business plans'}
                          onClick={() => isPro && setModes(prev => ({ ...prev, [acc.id]: 'smart' }))}
                          className={`flex items-center gap-1 text-xs px-2 py-0.5 rounded-md ${mode === 'smart' && isPro ? 'bg-primary-600/80 text-white' : isPro ? 'bg-slate-800 text-slate-400' : 'bg-slate-800/50 text-slate-600 cursor-not-allowed'}`}>
                          <Sparkles size={10} /> Smart {!isPro && <span className="text-[10px] ml-0.5 text-primary-600">Pro</span>}
                        </button>
                      </div>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    {allowanceUsed ? (
                      <a href="/upgrade" className="px-3 py-1.5 rounded-lg text-sm font-medium bg-amber-600 text-white">Upgrade to keep cleaning</a>
                    ) : (
                      <button disabled={!!activeRun} onClick={() => handleRun(acc)}
                        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium bg-gradient-to-r from-primary-600 to-primary-500 text-white disabled:opacity-40">
                        <Zap size={13} className={isRunning ? 'animate-pulse' : ''} />
                        {isRunning ? 'Running…' : 'Clean now'}
                      </button>
                    )}
                    <button onClick={() => handleDelete(acc.id)} title="Disconnect"
                      className="p-1.5 rounded-lg text-slate-600 hover:text-red-400 hover:bg-red-900/20">
                      <Trash2 size={15} />
                    </button>
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      )}

      <div className="space-y-4">
        <h2 className="text-lg font-semibold text-white">Connect a mailbox</h2>
        <div className="grid gap-3 sm:grid-cols-3">
          <button onClick={() => connectOAuth('gmail')}
            className="group flex items-center gap-4 rounded-2xl border border-border bg-surface p-4 hover:border-primary-500/60 text-left">
            <div className="w-10 h-10 rounded-xl bg-red-500/10 border border-red-500/20 flex items-center justify-center text-xl">📧</div>
            <div>
              <p className="font-semibold text-white">Gmail</p>
              <p className="text-xs text-slate-400">Sign in with Google</p>
            </div>
          </button>
          <button onClick={() => connectOAuth('microsoft')}
            className="group flex items-center gap-4 rounded-2xl border border-border bg-surface p-4 hover:border-primary-500/60 text-left">
            <div className="w-10 h-10 rounded-xl bg-blue-500/10 border border-blue-500/20 flex items-center justify-center text-xl">📨</div>
            <div>
              <p className="font-semibold text-white">Outlook &amp; Microsoft 365</p>
              <p className="text-xs text-slate-400">Hotmail, Live, work or school</p>
            </div>
          </button>
          <button onClick={() => setShowImap(v => !v)}
            className="group flex items-center gap-4 rounded-2xl border border-border bg-surface p-4 hover:border-primary-500/60 text-left">
            <div className="w-10 h-10 rounded-xl bg-purple-500/10 border border-purple-500/20 flex items-center justify-center text-xl">✉️</div>
            <div>
              <p className="font-semibold text-white">Other mailbox</p>
              <p className="text-xs text-slate-400">Yahoo · iCloud · AOL · Zoho · company</p>
            </div>
          </button>
        </div>
        {showImap && <ImapForm onConnected={() => { setShowImap(false); load() }} onError={setError} />}
        <details className="rounded-2xl border border-border bg-surface p-4 text-sm text-slate-400">
          <summary className="cursor-pointer text-slate-300 font-medium">Company email on Microsoft 365?</summary>
          <p className="mt-2 leading-relaxed">
            Use &quot;Outlook &amp; Microsoft 365&quot; and sign in with your work account. Many companies require their IT admin to
            approve new apps once. If you see &quot;Need admin approval&quot;, send your admin this approval link; after they approve,
            everyone in the company can connect.
          </p>
          <button onClick={() => api.getMicrosoftAdminConsentUrl().then(d => { setAdminLink(d.url); navigator.clipboard.writeText(d.url) }).catch(e => setError(e.message))}
            className="mt-2 text-primary-400 underline">Copy the admin approval link</button>
          {adminLink && !oauthError && <p className="mt-2 break-all text-xs text-slate-500">{adminLink}</p>}
        </details>
      </div>
    </div>
  )
}
