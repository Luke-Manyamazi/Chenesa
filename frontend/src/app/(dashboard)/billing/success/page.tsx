'use client'

import { Suspense, useEffect, useState } from 'react'
import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { CheckCircle, Loader2, Zap } from 'lucide-react'
import { api } from '@/lib/api'

function Status() {
  const params = useSearchParams()
  const paymentId = params.get('payment')
  const [status, setStatus] = useState<'pending' | 'paid' | 'failed' | 'cancelled'>(paymentId ? 'pending' : 'paid')

  useEffect(() => {
    if (!paymentId) return
    let tries = 0
    const check = async () => {
      try {
        const s = await api.paymentStatus(paymentId)
        setStatus(s.status)
        if (s.status === 'pending' && tries++ < 30) setTimeout(check, 4000)
      } catch { if (tries++ < 30) setTimeout(check, 4000) }
    }
    check()
  }, [paymentId])

  if (status === 'pending') {
    return (
      <div className="flex flex-col items-center gap-4 text-center">
        <Loader2 size={32} className="animate-spin text-primary-400" />
        <h1 className="text-xl font-bold text-white">Confirming your payment…</h1>
        <p className="text-slate-400 text-sm">This usually takes a few seconds.</p>
      </div>
    )
  }
  if (status !== 'paid') {
    return (
      <div className="text-center space-y-4">
        <h1 className="text-xl font-bold text-white">Payment not completed</h1>
        <p className="text-slate-400 text-sm">Nothing was charged. You can try again with another method.</p>
        <Link href="/upgrade" className="inline-block px-5 py-2.5 rounded-xl bg-primary-600 text-white text-sm font-semibold">Try again</Link>
      </div>
    )
  }
  return (
    <div className="flex flex-col items-center text-center space-y-6">
      <div className="w-16 h-16 rounded-2xl bg-green-500/10 border border-green-500/20 flex items-center justify-center">
        <CheckCircle size={32} className="text-green-400" />
      </div>
      <div className="space-y-2">
        <h1 className="text-2xl font-bold text-white">You&apos;re upgraded!</h1>
        <p className="text-slate-400 text-sm">Your new plan is active. Turn on automatic cleaning in Settings.</p>
      </div>
      <div className="flex flex-col sm:flex-row gap-3 w-full">
        <Link href="/dashboard" className="flex-1 flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-primary-600 to-primary-500 text-white text-sm font-semibold">
          <Zap size={14} /> Go to dashboard
        </Link>
        <Link href="/settings" className="flex-1 flex items-center justify-center px-5 py-2.5 rounded-xl border border-border text-slate-300 text-sm">
          Set up automatic cleaning
        </Link>
      </div>
    </div>
  )
}

export default function BillingSuccessPage() {
  return (
    <div className="flex items-center justify-center min-h-[60vh] max-w-md mx-auto">
      <Suspense><Status /></Suspense>
    </div>
  )
}
