'use client'

import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import {
  ArrowLeft, AlertCircle, Building2, CheckCircle, Crown, CreditCard, Loader2, Smartphone,
} from 'lucide-react'
import { api } from '@/lib/api'
import { PLANS, PLAN_FEATURES, type PlanKey } from '@/lib/plans'

type Provider = {
  key: 'payfast' | 'paynow'; label: string; currency: 'USD' | 'ZAR'; recurring: boolean
  periods: ('monthly' | 'annual')[]; methods: ('ecocash' | 'onemoney' | 'card')[]
  prices: Record<string, Record<string, number>>
}
type Region = 'ZW' | 'ZA'
type Method = 'ecocash' | 'onemoney' | 'card'

const METHOD_LABEL: Record<Method, string> = {
  ecocash: 'EcoCash', onemoney: 'OneMoney', card: 'Visa / Mastercard (incl. virtual cards)',
}

function money(amount: number, currency: string) {
  return currency === 'ZAR' ? `R${amount.toFixed(0)}` : `$${amount % 1 ? amount.toFixed(2) : amount}`
}

function submitPayFastForm(action: string, fields: Record<string, string>) {
  const form = document.createElement('form')
  form.method = 'POST'
  form.action = action
  Object.entries(fields).forEach(([k, v]) => {
    const input = document.createElement('input')
    input.type = 'hidden'; input.name = k; input.value = v
    form.appendChild(input)
  })
  document.body.appendChild(form)
  form.submit()
}

export default function UpgradePage() {
  const router = useRouter()
  const [providers, setProviders] = useState<Provider[]>([])
  const [current, setCurrent]     = useState<{ plan: string; end?: string; autoRenews: boolean; provider?: string }>({ plan: 'free', autoRenews: false })
  const [region, setRegion]       = useState<Region>('ZW')
  const [plan, setPlan]           = useState<PlanKey>('pro')
  const [period, setPeriod]       = useState<'monthly' | 'annual'>('monthly')
  const [method, setMethod]       = useState<Method>('ecocash')
  const [phone, setPhone]         = useState('')
  const [busy, setBusy]           = useState(false)
  const [waiting, setWaiting]     = useState<{ id: string; instructions: string } | null>(null)
  const [error, setError]         = useState<string | null>(null)
  const [loading, setLoading]     = useState(true)
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  useEffect(() => {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''
    const guess: Region = tz === 'Africa/Johannesburg' ? 'ZA' : 'ZW'
    setRegion(guess)
    Promise.all([api.billingOptions(guess), api.getSubscription()])
      .then(([opts, sub]) => {
        setProviders(opts.providers ?? [])
        setCurrent({ plan: sub.plan, end: sub.subscription_end, autoRenews: sub.auto_renews, provider: sub.provider })
      })
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
    return () => { if (pollRef.current) clearInterval(pollRef.current) }
  }, [])

  const provider = providers.find(p => p.key === (region === 'ZW' ? 'paynow' : 'payfast'))
  const effectivePeriod = provider?.periods.includes(period) ? period : 'monthly'
  const price = provider?.prices?.[plan]?.[effectivePeriod]

  const startPolling = (id: string) => {
    pollRef.current = setInterval(async () => {
      try {
        const s = await api.paymentStatus(id)
        if (s.status === 'paid') {
          clearInterval(pollRef.current!)
          router.push(`/billing/success?payment=${id}`)
        } else if (s.status === 'failed' || s.status === 'cancelled') {
          clearInterval(pollRef.current!)
          setWaiting(null)
          setError('The payment was cancelled or declined. You can try again.')
        }
      } catch { /* keep polling */ }
    }, 4000)
  }

  const pay = async () => {
    if (!provider) return
    setBusy(true); setError(null)
    try {
      const res = await api.checkoutBilling({
        plan, provider: provider.key, period: effectivePeriod,
        method: provider.key === 'payfast' ? 'card' : method,
        phone: method === 'card' ? undefined : phone,
      })
      if (res.kind === 'form') return submitPayFastForm(res.action, res.fields)
      if (res.kind === 'redirect') { window.location.href = res.url; return }
      setWaiting({ id: res.payment_id, instructions: res.instructions })
      startPolling(res.payment_id)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Checkout failed')
    } finally {
      setBusy(false)
    }
  }

  const cancel = async () => {
    if (!confirm('Stop automatic renewal? You keep your plan until the end of the period you paid for.')) return
    setBusy(true); setError(null)
    try {
      await api.cancelSubscription()
      setCurrent(c => ({ ...c, autoRenews: false }))
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Cancellation failed')
    } finally { setBusy(false) }
  }

  if (loading) {
    return <div className="flex justify-center py-24"><Loader2 className="animate-spin text-slate-500" /></div>
  }

  const isPaid = current.plan !== 'free'
  const endDate = current.end ? new Date(current.end).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' }) : null

  return (
    <div className="w-full max-w-3xl space-y-8">
      <Link href="/dashboard" className="inline-flex items-center gap-2 text-sm text-slate-500 hover:text-slate-300">
        <ArrowLeft size={14} /> Back to dashboard
      </Link>

      <div className="space-y-2">
        <h1 className="text-3xl font-bold text-white tracking-tight">Plans</h1>
        <p className="text-slate-400">Prices in US dollars. Pay with EcoCash, OneMoney or card in Zimbabwe, or by card / Instant EFT in South Africa.</p>
      </div>

      {isPaid && (
        <div className="rounded-2xl border border-green-500/25 bg-green-950/20 p-5 flex flex-wrap items-center justify-between gap-3">
          <div className="text-sm">
            <p className="text-green-300 font-semibold">You&apos;re on {PLANS[current.plan as PlanKey]?.name ?? current.plan}</p>
            <p className="text-green-500/80">
              {current.autoRenews ? `Renews automatically. Next charge around ${endDate}.`
                : endDate ? `Paid until ${endDate}. Pay again any time to extend.` : 'No end date.'}
            </p>
          </div>
          {current.autoRenews && (
            <button onClick={cancel} disabled={busy} className="text-xs text-slate-400 hover:text-red-400 underline">
              Stop automatic renewal
            </button>
          )}
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-500/30 bg-red-950/20 px-4 py-3 text-sm text-red-400">
          <AlertCircle size={14} /> {error}
        </div>
      )}

      {/* Plans */}
      <div className="grid gap-4 sm:grid-cols-2">
        {(['pro', 'business'] as PlanKey[]).map(k => {
          const p = PLANS[k]
          const Icon = k === 'pro' ? Crown : Building2
          const selected = plan === k
          return (
            <button key={k} onClick={() => setPlan(k)}
              className={`text-left rounded-2xl border p-5 space-y-4 transition-all
                ${selected ? 'border-primary-500 ring-2 ring-primary-500/30 bg-primary-950/20' : 'border-border bg-surface hover:border-slate-600'}`}>
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-white font-semibold"><Icon size={16} /> {p.name}</span>
                {selected && <CheckCircle size={16} className="text-primary-400" />}
              </div>
              <p><span className="text-3xl font-bold text-white">${p.usdMonthly}</span><span className="text-slate-500 text-sm">/month</span></p>
              <ul className="space-y-1.5">
                {PLAN_FEATURES[k].map(f => (
                  <li key={f} className="flex items-center gap-2 text-sm text-slate-300">
                    <CheckCircle size={13} className="text-green-400 flex-shrink-0" /> {f}
                  </li>
                ))}
              </ul>
            </button>
          )
        })}
      </div>

      {/* Checkout */}
      <div className="rounded-2xl border border-border bg-surface p-6 space-y-5">
        <div className="space-y-2">
          <p className="text-sm font-semibold text-white">Where are you paying from?</p>
          <div className="flex gap-2">
            {([['ZW', '🇿🇼 Zimbabwe'], ['ZA', '🇿🇦 South Africa / other']] as [Region, string][]).map(([r, label]) => (
              <button key={r} onClick={() => { setRegion(r); setWaiting(null) }}
                className={`px-4 py-2 rounded-xl text-sm border ${region === r ? 'border-primary-500 text-white bg-primary-950/30' : 'border-border text-slate-400'}`}>
                {label}
              </button>
            ))}
          </div>
        </div>

        {!provider ? (
          <p className="text-sm text-amber-400">Payments for this region are being set up. Please check back soon.</p>
        ) : (
          <>
            {provider.periods.length > 1 && (
              <div className="flex gap-2">
                {provider.periods.map(per => (
                  <button key={per} onClick={() => setPeriod(per)}
                    className={`px-4 py-2 rounded-xl text-sm border ${effectivePeriod === per ? 'border-primary-500 text-white bg-primary-950/30' : 'border-border text-slate-400'}`}>
                    {per === 'monthly' ? '1 month' : '12 months (2 months free)'}
                  </button>
                ))}
              </div>
            )}

            {provider.key === 'paynow' && (
              <div className="space-y-3">
                <div className="flex flex-wrap gap-2">
                  {provider.methods.map(m => (
                    <button key={m} onClick={() => setMethod(m)}
                      className={`flex items-center gap-2 px-4 py-2 rounded-xl text-sm border ${method === m ? 'border-primary-500 text-white bg-primary-950/30' : 'border-border text-slate-400'}`}>
                      {m === 'card' ? <CreditCard size={14} /> : <Smartphone size={14} />} {METHOD_LABEL[m]}
                    </button>
                  ))}
                </div>
                {method !== 'card' && (
                  <input value={phone} onChange={e => setPhone(e.target.value)} inputMode="tel"
                    placeholder={method === 'ecocash' ? 'EcoCash number, e.g. 0771234567' : 'OneMoney number, e.g. 0711234567'}
                    className="w-full rounded-xl bg-slate-900 border border-border px-4 py-2.5 text-sm text-white placeholder-slate-600" />
                )}
                <p className="text-xs text-slate-500">
                  Paid through Paynow in USD. Each payment covers the period you choose; we&apos;ll remind you before it ends.
                </p>
              </div>
            )}

            {provider.key === 'payfast' && (
              <p className="text-xs text-slate-500">
                Paid securely through PayFast in rand ({money(provider.prices[plan].monthly, 'ZAR')} ≈ ${PLANS[plan].usdMonthly}).
                Renews monthly; stop any time.
              </p>
            )}

            {waiting ? (
              <div className="rounded-xl border border-primary-500/30 bg-primary-950/20 p-4 text-sm text-primary-200 flex gap-3">
                <Loader2 size={16} className="animate-spin flex-shrink-0 mt-0.5" />
                <div>
                  <p className="font-semibold">Approve the payment on your phone</p>
                  <p className="text-primary-300/80">{waiting.instructions}</p>
                </div>
              </div>
            ) : (
              <button onClick={pay} disabled={busy || (provider.key === 'paynow' && method !== 'card' && phone.length < 9)}
                className="w-full flex items-center justify-center gap-2 py-3 rounded-xl bg-gradient-to-r from-primary-600 to-primary-500 text-white font-semibold disabled:opacity-50">
                {busy ? <Loader2 size={16} className="animate-spin" /> : null}
                Pay {price !== undefined ? money(price, provider.currency) : ''} for {PLANS[plan].name}
              </button>
            )}
          </>
        )}
      </div>
    </div>
  )
}
