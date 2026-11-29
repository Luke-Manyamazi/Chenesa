'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { Loader2, Users, UserPlus, Trash2, CheckCircle, AlertCircle } from 'lucide-react'
import { api } from '@/lib/api'

type Member = {
  id: string; email: string; status: 'invited' | 'active'
  emails_used_this_month: number; mailboxes: number; joined_at: string | null
}
type TeamData = {
  can_manage: boolean; seats: number
  owner: { team: { id: string; name: string }; members: Member[] } | null
  membership: { id: string; team_name: string; owner_email: string; active: boolean } | null
  invites: { id: string; team_name: string; owner_email: string }[]
}

export default function TeamPage() {
  const [data, setData] = useState<TeamData | null>(null)
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = async () => {
    try {
      const d: TeamData = await api.getTeam()
      setData(d)
      setName(d.owner?.team.name ?? '')
    } catch (e: any) { setError(e.message) }
  }
  useEffect(() => { load() }, [])

  const act = async (fn: () => Promise<unknown>, ok?: string) => {
    setBusy(true); setError(''); setNotice('')
    try { await fn(); if (ok) setNotice(ok); await load() }
    catch (e: any) { setError(e.message) }
    setBusy(false)
  }

  if (!data) return <div className="flex justify-center py-24"><Loader2 className="animate-spin text-slate-500" /></div>

  const members = data.owner?.members ?? []
  const seatsLeft = data.seats - 1 - members.length

  return (
    <div className="w-full max-w-3xl space-y-8">
      <div>
        <h1 className="text-2xl font-bold text-white flex items-center gap-2"><Users size={22} /> Team</h1>
        <p className="text-slate-400 mt-1">
          On Business, add up to {data.seats - 1} colleagues. They get Business features on their own mailboxes;
          you see how much each person uses. Nobody sees anyone else&apos;s email.
        </p>
      </div>

      {error && <p className="flex items-center gap-2 text-sm text-red-400"><AlertCircle size={14} /> {error}</p>}
      {notice && <p className="flex items-center gap-2 text-sm text-green-400"><CheckCircle size={14} /> {notice}</p>}

      {data.invites.map(inv => (
        <div key={inv.id} className="rounded-2xl border border-primary-500/30 bg-primary-950/20 p-5 flex items-center justify-between gap-4">
          <p className="text-sm text-slate-200">
            <strong>{inv.owner_email}</strong> invited you to <strong>{inv.team_name}</strong>.
          </p>
          <button disabled={busy} onClick={() => act(() => api.acceptInvite(inv.id), 'You joined the team.')}
            className="px-4 py-2 rounded-xl bg-primary-600 text-white text-sm font-semibold">Join</button>
        </div>
      ))}

      {data.membership && (
        <div className="rounded-2xl border border-border bg-surface p-5 flex items-center justify-between gap-4">
          <div className="text-sm">
            <p className="text-white font-semibold">{data.membership.team_name}</p>
            <p className="text-slate-400">
              Managed by {data.membership.owner_email}.{' '}
              {data.membership.active ? 'Business features are on.' : 'The team owner\'s Business plan has ended.'}
            </p>
          </div>
          <button disabled={busy} onClick={() => confirm('Leave this team?') && act(() => api.leaveTeam())}
            className="text-xs text-slate-400 hover:text-red-400 underline">Leave team</button>
        </div>
      )}

      {!data.can_manage && !data.membership && (
        <div className="rounded-2xl border border-dashed border-slate-700 p-8 text-center space-y-3">
          <p className="text-slate-300">Teams are part of the Business plan ($15/month for 5 people).</p>
          <Link href="/upgrade" className="inline-block px-4 py-2 rounded-xl bg-primary-600 text-white text-sm font-semibold">See Business</Link>
        </div>
      )}

      {data.can_manage && (
        <div className="rounded-2xl border border-border bg-surface p-6 space-y-5">
          {data.owner && (
            <form onSubmit={e => { e.preventDefault(); act(() => api.renameTeam(name), 'Team renamed.') }} className="flex gap-2">
              <input value={name} onChange={e => setName(e.target.value)}
                className="flex-1 rounded-xl bg-slate-900 border border-border px-4 py-2 text-sm text-white" />
              <button className="px-3 py-2 rounded-xl border border-border text-sm text-slate-300">Rename</button>
            </form>
          )}

          <form onSubmit={e => { e.preventDefault(); act(() => api.inviteMember(email), `Invitation sent to ${email}.`).then(() => setEmail('')) }}
            className="flex gap-2">
            <input type="email" required value={email} onChange={e => setEmail(e.target.value)}
              placeholder="colleague@company.co.za" disabled={seatsLeft <= 0}
              className="flex-1 rounded-xl bg-slate-900 border border-border px-4 py-2 text-sm text-white placeholder-slate-600" />
            <button disabled={busy || seatsLeft <= 0}
              className="flex items-center gap-2 px-4 py-2 rounded-xl bg-primary-600 text-white text-sm font-semibold disabled:opacity-50">
              <UserPlus size={14} /> Invite
            </button>
          </form>
          <p className="text-xs text-slate-500">{Math.max(0, seatsLeft)} of {data.seats - 1} seats left. They&apos;ll get an email to sign up, or see the invite when they log in.</p>

          {members.length > 0 && (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-[10px] uppercase tracking-wider text-slate-500 text-left">
                  <th className="py-2">Person</th><th>Status</th><th className="text-right">Emails this month</th><th className="text-right">Mailboxes</th><th />
                </tr>
              </thead>
              <tbody>
                {members.map(m => (
                  <tr key={m.id} className="border-t border-border/50">
                    <td className="py-2.5 text-slate-200">{m.email}</td>
                    <td className={m.status === 'active' ? 'text-green-400' : 'text-amber-400'}>{m.status === 'active' ? 'Active' : 'Invited'}</td>
                    <td className="text-right text-slate-300 tabular-nums">{m.emails_used_this_month.toLocaleString()}</td>
                    <td className="text-right text-slate-300 tabular-nums">{m.mailboxes}</td>
                    <td className="text-right">
                      <button onClick={() => confirm(`Remove ${m.email}?`) && act(() => api.removeMember(m.id))}
                        className="p-1.5 text-slate-500 hover:text-red-400"><Trash2 size={14} /></button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  )
}
