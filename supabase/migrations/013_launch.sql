-- ─── Migration 013: Launch — USD plans, payments, Microsoft accounts,
--     auto-clean scheduler, teams, and a profile-security fix ─────────────────

-- 1. SECURITY: users could previously UPDATE any column of their own profile
--    through the public Supabase client (anon key), including
--    subscription_plan and is_admin. Lock updates down to safe columns only.
--    All plan/billing/admin changes go through the backend (service role).
DROP POLICY IF EXISTS "Users can update own profile" ON profiles;
REVOKE UPDATE ON profiles FROM anon, authenticated;
GRANT  UPDATE (old_read_days) ON profiles TO authenticated;
CREATE POLICY "Users can update own profile prefs" ON profiles
  FOR UPDATE USING (auth.uid() = id) WITH CHECK (auth.uid() = id);

-- The old admin policy queried profiles from inside a profiles policy, which
-- can recurse. Admin reads go through the backend, so keep the simple rule.
DROP POLICY IF EXISTS "Admins can read all profiles" ON profiles;
DROP POLICY IF EXISTS "Users can view own profile" ON profiles;
CREATE POLICY "Users can view own profile" ON profiles
  FOR SELECT USING (auth.uid() = id);

-- 2. Billing fields on profiles
ALTER TABLE profiles
  ADD COLUMN IF NOT EXISTS subscription_provider TEXT
    CHECK (subscription_provider IN ('payfast', 'paynow', 'manual')),
  ADD COLUMN IF NOT EXISTS billing_country TEXT,
  ADD COLUMN IF NOT EXISTS auto_clean_enabled BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS auto_clean_mode TEXT NOT NULL DEFAULT 'safe'
    CHECK (auto_clean_mode IN ('safe', 'aggressive', 'smart'));

-- Plans are now free / pro / business (basic retired → pro)
UPDATE profiles SET subscription_plan = 'pro' WHERE subscription_plan = 'basic';
ALTER TABLE profiles DROP CONSTRAINT IF EXISTS profiles_subscription_plan_check;
ALTER TABLE profiles ADD CONSTRAINT profiles_subscription_plan_check
  CHECK (subscription_plan IN ('free', 'pro', 'business'));

-- 3. Payments ledger (PayFast + Paynow)
CREATE TABLE IF NOT EXISTS payments (
  id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id         UUID        NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  provider        TEXT        NOT NULL CHECK (provider IN ('payfast', 'paynow')),
  plan            TEXT        NOT NULL CHECK (plan IN ('pro', 'business')),
  period          TEXT        NOT NULL DEFAULT 'monthly' CHECK (period IN ('monthly', 'annual')),
  method          TEXT,
  amount          NUMERIC(10,2) NOT NULL,
  currency        TEXT        NOT NULL CHECK (currency IN ('USD', 'ZAR')),
  status          TEXT        NOT NULL DEFAULT 'pending'
                              CHECK (status IN ('pending', 'paid', 'failed', 'cancelled')),
  provider_ref    TEXT,
  poll_url        TEXT,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  paid_at         TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_payments_user ON payments(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_payments_pending ON payments(status) WHERE status = 'pending';
ALTER TABLE payments ENABLE ROW LEVEL SECURITY;
CREATE POLICY "Users view own payments" ON payments FOR SELECT USING (auth.uid() = user_id);

-- 4. Email accounts: Microsoft OAuth + scheduler bookkeeping
ALTER TABLE email_accounts
  ADD COLUMN IF NOT EXISTS last_auto_run_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS last_error TEXT;
ALTER TABLE email_accounts DROP CONSTRAINT IF EXISTS email_accounts_type_check;
ALTER TABLE email_accounts ADD CONSTRAINT email_accounts_type_check
  CHECK (type IN ('gmail', 'imap', 'microsoft'));

-- 5. Runs: remember how they were started
ALTER TABLE cleaning_runs
  ADD COLUMN IF NOT EXISTS trigger TEXT NOT NULL DEFAULT 'manual'
    CHECK (trigger IN ('manual', 'scheduled'));
CREATE INDEX IF NOT EXISTS idx_cleaning_runs_user_started
  ON cleaning_runs(user_id, started_at DESC);

-- deleted_emails.email_id now holds a provider-stable reference
-- (Gmail id, Graph immutable id, or IMAP Message-ID) used by undo.
ALTER TABLE deleted_emails ADD COLUMN IF NOT EXISTS restored_at TIMESTAMPTZ;

-- 6. Teams (Business plan: owner + up to 4 members)
CREATE TABLE IF NOT EXISTS teams (
  id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id   UUID        NOT NULL UNIQUE REFERENCES profiles(id) ON DELETE CASCADE,
  name       TEXT        NOT NULL DEFAULT 'My team',
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS team_members (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  team_id     UUID        NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  user_id     UUID        REFERENCES profiles(id) ON DELETE CASCADE,
  email       TEXT        NOT NULL,
  status      TEXT        NOT NULL DEFAULT 'invited' CHECK (status IN ('invited', 'active')),
  invited_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  joined_at   TIMESTAMPTZ,
  UNIQUE (team_id, email)
);
CREATE UNIQUE INDEX IF NOT EXISTS team_members_one_team_per_user
  ON team_members(user_id) WHERE user_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_team_members_email ON team_members(lower(email));
ALTER TABLE teams        ENABLE ROW LEVEL SECURITY;
ALTER TABLE team_members ENABLE ROW LEVEL SECURITY;
CREATE POLICY "Owners view own team" ON teams FOR SELECT USING (auth.uid() = owner_id);
CREATE POLICY "Members view own membership" ON team_members FOR SELECT USING (auth.uid() = user_id);

-- 7. Free runs are no longer the limit (monthly email allowance replaces them)
ALTER TABLE profiles ALTER COLUMN free_runs_limit SET DEFAULT 0;
