import { COMPANY, CONTACT_EMAIL, LEGAL_UPDATED } from '@/lib/legal'

export const metadata = { title: 'Privacy Policy — Chenesa' }

export default function PrivacyPage() {
  return (
    <article className="prose prose-invert max-w-3xl mx-auto px-6 py-16 text-slate-300 space-y-6 text-sm leading-relaxed">
      <h1 className="text-3xl font-bold text-white">Privacy Policy</h1>
      <p className="text-slate-500">Last updated {LEGAL_UPDATED}</p>

      <p>Chenesa is run by {COMPANY} (&quot;we&quot;). This policy explains what we collect when you use Chenesa to clean your
        email, why, and the choices you have. We follow South Africa&apos;s Protection of Personal Information Act (POPIA)
        and Zimbabwe&apos;s Cyber and Data Protection Act.</p>

      <h2 className="text-xl font-semibold text-white">What we collect</h2>
      <ul className="list-disc pl-6 space-y-1">
        <li><strong>Account details:</strong> your email address and login.</li>
        <li><strong>Mailbox access:</strong> the sign-in token (Google or Microsoft) or app password you give us, stored encrypted.</li>
        <li><strong>Email metadata we read to clean:</strong> sender, subject, date, read status, size, a short preview, and
          headers such as List-Unsubscribe. We do not download attachments or store full email bodies.</li>
        <li><strong>Cleaning history:</strong> for each email we move, the sender, subject, category and a stable message
          reference, so you can review and undo.</li>
        <li><strong>Billing:</strong> plan, amounts and payment references from PayFast or Paynow. We never see or store card numbers or mobile-money PINs.</li>
      </ul>

      <h2 className="text-xl font-semibold text-white">How we use it</h2>
      <p>Only to provide Chenesa: sorting and moving emails you ask us to clean, showing your history and storage analysis,
        undoing runs, running automatic cleaning if you turn it on, billing, and support. We do not sell your data,
        use it for advertising, or let people read your email. Emails are moved to Trash or Archive, never permanently deleted.</p>

      <h2 className="text-xl font-semibold text-white">AI processing</h2>
      <p>If you choose AI Smart Cleanup (paid plans), the sender, subject, date, read status and a preview of up to 200
        characters for emails our rules could not classify are sent to Anthropic&apos;s Claude API to decide whether they are
        junk. Anthropic processes this to return a result and does not use API data to train its models.</p>

      <h2 className="text-xl font-semibold text-white">Google user data</h2>
      <p>Chenesa&apos;s use and transfer of information received from Google APIs adheres to the{' '}
        <a className="text-primary-400 underline" href="https://developers.google.com/terms/api-services-user-data-policy">Google API Services User Data Policy</a>,
        including the Limited Use requirements. We use Gmail access only to provide the cleaning features you see in the app,
        do not transfer it to others except as needed to provide those features (such as the AI step above, when you choose it),
        to comply with law, or with your consent, and no person reads your emails unless you ask us to for support or the law requires it.</p>

      <h2 className="text-xl font-semibold text-white">Microsoft accounts</h2>
      <p>For Outlook, Hotmail and Microsoft 365 we use Microsoft Graph with the Mail.ReadWrite permission to read message
        metadata and move messages between your folders, under the same rules as above.</p>

      <h2 className="text-xl font-semibold text-white">Where data is kept</h2>
      <p>Our database runs on Supabase, our API on Railway and our website on Vercel. These providers may store data
        outside South Africa and Zimbabwe; we use them under their data-protection terms.</p>

      <h2 className="text-xl font-semibold text-white">How long we keep it</h2>
      <p>Until you delete your account. Disconnecting a mailbox deletes its stored token straight away. Billing records may be
        kept as long as tax law requires.</p>

      <h2 className="text-xl font-semibold text-white">Your choices</h2>
      <ul className="list-disc pl-6 space-y-1">
        <li>Disconnect any mailbox in the app, or revoke access from your Google or Microsoft account settings.</li>
        <li>Delete your account and data any time in Settings → Delete my account.</li>
        <li>Ask for a copy or correction of your data, or complain, by emailing <a className="text-primary-400" href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>.
          In South Africa you may also complain to the Information Regulator.</li>
      </ul>

      <h2 className="text-xl font-semibold text-white">Contact</h2>
      <p>{COMPANY} · <a className="text-primary-400" href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a></p>
    </article>
  )
}
