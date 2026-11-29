# Deploying Chenesa — step by step

Plan for about 2–3 hours the first time. Do the steps in order; each one gives you
values the next one needs. Keep a private note open and paste every key into it as
you go (never commit them).

| Piece | Where | Cost to start |
|---|---|---|
| Database + login | Supabase | Free tier |
| API (FastAPI, `backend/`) | Railway | ~$5/month |
| Website (Next.js, `frontend/`) | Vercel | Free tier |
| Gmail sign-in | Google Cloud | Free |
| Outlook / Microsoft 365 sign-in | Microsoft Entra | Free |
| South Africa payments | PayFast | Per-transaction fees |
| Zimbabwe payments | Paynow | Per-transaction fees |
| Hourly scheduler | GitHub Actions | Free |

---

## 1. Supabase (database + user accounts)

1. supabase.com → **New project** → name `chenesa`, pick region **Europe West (London)** or the closest to Johannesburg, set a strong database password.
2. **SQL Editor** → run every file in `supabase/migrations/` **in number order**, `001` to `013`. Paste each file, click **Run**, wait for "Success".
3. **Project Settings → API**: copy
   - Project URL → `SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_URL`
   - `anon` public key → `NEXT_PUBLIC_SUPABASE_ANON_KEY`
   - `service_role` key → `SUPABASE_SERVICE_ROLE_KEY` (secret — backend only)
   - JWT secret → `SUPABASE_JWT_SECRET`
4. **Authentication → URL Configuration**: Site URL = your Vercel URL (step 3, come back after); add `https://YOUR-SITE/api/auth/callback` and `https://YOUR-SITE/team` to Redirect URLs.
5. Make yourself admin after you first sign up: SQL Editor →
   `update profiles set is_admin = true where email = 'you@example.com';`

## 2. Railway (the API)

1. railway.app → **New Project → Deploy from GitHub repo** → `chenesa` → set **Root Directory** to `backend`. Railway uses the Dockerfile.
2. **Settings → Networking → Generate domain**. This is your `BACKEND_URL`, e.g. `https://chenesa-production.up.railway.app`.
3. **Variables** — add everything from `backend/.env.example`. To make the two secrets, run locally:
   - `ENCRYPTION_KEY`: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
   - `SCHEDULER_SECRET`: `python -c "import secrets; print(secrets.token_urlsafe(32))"`
   - **Never change `ENCRYPTION_KEY` later** — saved mailbox logins can't be read without it.
4. Open `BACKEND_URL/health` — you should see `{"status":"ok"}`.

## 3. Vercel (the website)

1. vercel.com → **Add New → Project** → import `chenesa` → **Root Directory** `frontend`.
2. Environment variables:
   - `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`
   - `SUPABASE_SERVICE_ROLE_KEY` (server-only; used by the dashboard)
   - `NEXT_PUBLIC_BACKEND_URL` = your Railway URL
3. Deploy. Put the Vercel URL into Railway as `FRONTEND_URL`, and into Supabase (step 1.4).

## 4. Google (Gmail)

1. console.cloud.google.com → new project `Chenesa` → **APIs & Services → Library → Gmail API → Enable**.
2. **OAuth consent screen** → External → app name Chenesa, support email, logo, home page = Vercel URL,
   privacy policy = `https://YOUR-SITE/privacy`, terms = `https://YOUR-SITE/terms`.
   Scopes: add `https://www.googleapis.com/auth/gmail.modify`.
3. **Test users**: add up to 100 Gmail addresses (yours first). While the app is in *Testing*, only these can connect.
4. **Credentials → Create credentials → OAuth client ID → Web application** →
   Authorised redirect URI: `BACKEND_URL/auth/gmail/callback`. Copy the client ID and secret into Railway
   (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`).
5. To open Gmail to everyone later: **Publish app → Prepare for verification**. `gmail.modify` is a restricted
   scope, so Google also requires a yearly CASA security assessment. Until then, people beyond your 100 test users
   can still connect Gmail with an **app password** under "Other mailbox".

## 5. Microsoft (Outlook.com, Hotmail, Microsoft 365)

1. entra.microsoft.com → **App registrations → New registration**
   - Name: Chenesa
   - Supported account types: **Accounts in any organizational directory and personal Microsoft accounts**
   - Redirect URI: Web → `BACKEND_URL/auth/microsoft/callback`
2. Copy **Application (client) ID** → `MICROSOFT_CLIENT_ID`.
3. **Certificates & secrets → New client secret** (24 months) → copy the *Value* → `MICROSOFT_CLIENT_SECRET`. Put a reminder in your calendar to renew it.
4. **API permissions → Add → Microsoft Graph → Delegated**: `Mail.ReadWrite`, `User.Read`, `offline_access`, `openid`, `email`.
5. **Branding & properties**: add home page, privacy and terms URLs.
6. Strongly recommended: **publisher verification** (needs a free Microsoft Partner Network ID for Camluk Technologies).
   Without it, many companies block users from approving the app. Company users can still connect once their IT admin
   approves Chenesa with the link on the Mailboxes page.
7. Railway: `MICROSOFT_REDIRECT_URI=BACKEND_URL/auth/microsoft/callback`, `MICROSOFT_TENANT=common`.

## 6. PayFast (South Africa)

1. **Test first** with PayFast's public sandbox: `PAYFAST_MERCHANT_ID=10000100`, `PAYFAST_MERCHANT_KEY=46f0cd694581a`,
   `PAYFAST_PASSPHRASE=jt7NOE43FZPn`, `PAYFAST_SANDBOX=true`. Use the sandbox's test card at checkout.
2. Live: payfast.io → register a business account (Camluk Technologies) → **Settings → Developer Settings**:
   copy Merchant ID and Key, set a **Passphrase**, and turn on **Recurring Billing / Subscriptions**.
3. Railway: live values and `PAYFAST_SANDBOX=false`. Prices: `PAYFAST_PRO_ZAR=95`, `PAYFAST_BUSINESS_ZAR=279` (change any time).

## 7. Paynow (Zimbabwe — EcoCash, OneMoney, cards)

1. paynow.co.zw → sign in / register the merchant account → **Receive Payment Links → New Integration** →
   type "3rd party shopping cart or other integration" → **USD** wallet. Copy the Integration ID and Key.
2. Railway: `PAYNOW_INTEGRATION_ID`, `PAYNOW_INTEGRATION_KEY`, `PAYNOW_AUTH_EMAIL` (your Paynow login email — test mode only
   accepts payments started with the merchant's own email).
3. Test mode: Paynow provides test mobile numbers that simulate success, delay, cancel and insufficient funds
   (see "Express Checkout Test Mode" in Paynow's developer docs). Then ask Paynow to set the integration **live**.

## 8. Scheduler (automatic cleaning, expiries, Paynow checks)

GitHub repo → **Settings → Secrets and variables → Actions → New repository secret**:
- `CHENESA_BACKEND_URL` = Railway URL
- `CHENESA_SCHEDULER_SECRET` = the same `SCHEDULER_SECRET` as Railway

Then **Actions → Chenesa scheduler → Run workflow** once; it should finish green. It then runs every hour.

---

## Launch test checklist (do all of these yourself)

- [ ] Sign up, confirm the email, log in.
- [ ] **Gmail (free plan)**: Mailboxes → Gmail → approve → Storage → Analyse → Clean now in **Safe** mode → check Gmail: newsletters are in *All Mail*, not deleted.
- [ ] History → **Undo** that run → the emails are back in the inbox.
- [ ] Clean again in **Thorough** mode → junk is in Gmail *Trash* → Undo works.
- [ ] Usage bar on Mailboxes shows the emails used out of 1,000.
- [ ] Try adding a second mailbox on Free → you're told to upgrade.
- [ ] **Outlook/Hotmail**: Mailboxes → Outlook & Microsoft 365 → approve → clean → items appear in *Deleted Items* → Undo.
- [ ] **Yahoo or iCloud**: create an app password → Other mailbox → connect → clean → Trash → Undo.
- [ ] **Paynow test**: Plans → Zimbabwe → EcoCash with a test number → approve → plan becomes Pro.
- [ ] **PayFast sandbox**: Plans → South Africa → pay → plan becomes Pro; *Stop automatic renewal* works.
- [ ] Settings → turn on **Automatic cleaning** → run the scheduler workflow → History shows a "scheduled" run.
- [ ] On Business: Team → invite a second email → sign up with it → accept → that account shows Business.
- [ ] Settings → **Delete my account** on a throwaway account.
- [ ] Admin page shows users, revenue and lets you comp a plan.

## Running the tests

```bash
cd backend && pip install -r requirements.txt -r requirements-dev.txt && pytest -q
cd frontend && npm install && npx tsc --noEmit && npm run build
```

Database security test against a local Postgres 16 (checks users can't raise their own plan):

```bash
createdb chenesa_test
psql -d chenesa_test -f supabase/tests/supabase_stub.sql
for f in supabase/migrations/0*.sql; do psql -d chenesa_test -f "$f"; done
psql -d chenesa_test -f supabase/tests/rls_test.sql
```
