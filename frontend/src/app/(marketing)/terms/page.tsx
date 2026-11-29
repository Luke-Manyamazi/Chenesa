import { COMPANY, CONTACT_EMAIL, LEGAL_UPDATED } from '@/lib/legal'

export const metadata = { title: 'Terms of Service — Chenesa' }

export default function TermsPage() {
  return (
    <article className="max-w-3xl mx-auto px-6 py-16 text-slate-300 space-y-6 text-sm leading-relaxed">
      <h1 className="text-3xl font-bold text-white">Terms of Service</h1>
      <p className="text-slate-500">Last updated {LEGAL_UPDATED}</p>

      <p>These terms are an agreement between you and {COMPANY} for use of Chenesa. By creating an account you accept them.</p>

      <h2 className="text-xl font-semibold text-white">The service</h2>
      <p>Chenesa sorts the email in mailboxes you connect and moves messages it judges to be junk, marketing, social
        notifications or old read mail to your Trash or Archive folder, according to the mode you choose. It never
        permanently deletes email. You can undo a run from History while the messages are still in Trash or Archive;
        most providers empty Trash after about 30 days.</p>

      <h2 className="text-xl font-semibold text-white">Your responsibilities</h2>
      <ul className="list-disc pl-6 space-y-1">
        <li>Only connect mailboxes you own or are authorised to manage.</li>
        <li>Review your Trash before your provider empties it if you are unsure about a run. Use keep rules for senders that matter.</li>
        <li>Do not misuse the service or try to access other people&apos;s data.</li>
      </ul>

      <h2 className="text-xl font-semibold text-white">Plans and payment</h2>
      <p>Prices are shown in US dollars. In South Africa, PayFast charges the rand amount shown at checkout every month until
        you stop renewal. In Zimbabwe, each Paynow payment (EcoCash, OneMoney or card) buys the period you choose and does
        not renew automatically. Stopping renewal keeps your plan until the paid period ends; we do not give partial refunds
        except where the law requires. Monthly email allowances reset on the 1st of each month.</p>

      <h2 className="text-xl font-semibold text-white">Availability and liability</h2>
      <p>We work to keep Chenesa reliable but provide it &quot;as is&quot;. To the extent the law allows, our total liability is
        limited to the amount you paid us in the 3 months before a claim. Nothing in these terms limits rights you have under
        consumer-protection law.</p>

      <h2 className="text-xl font-semibold text-white">Ending</h2>
      <p>You can delete your account at any time in Settings. We may suspend accounts that break these terms.</p>

      <h2 className="text-xl font-semibold text-white">Contact</h2>
      <p><a className="text-primary-400" href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a></p>
    </article>
  )
}
