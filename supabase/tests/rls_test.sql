-- Run after all migrations. Fails (ON_ERROR_STOP) if a user can raise
-- their own plan or make themselves admin through the public API role.
\set ON_ERROR_STOP 1
INSERT INTO auth.users VALUES ('11111111-1111-1111-1111-111111111111', 'luke@example.com'),
                              ('22222222-2222-2222-2222-222222222222', 'tari@example.com');

SET ROLE authenticated;
SELECT set_config('request.jwt.claim.sub', '11111111-1111-1111-1111-111111111111', false);

-- allowed: own preference column
UPDATE profiles SET old_read_days = 90 WHERE id = auth.uid();

-- allowed: read own profile only
DO $$ BEGIN
  IF (SELECT count(*) FROM profiles) <> 1 THEN RAISE EXCEPTION 'user can see other profiles'; END IF;
END $$;

-- blocked: plan / admin / billing columns
DO $$ BEGIN
  BEGIN
    UPDATE profiles SET subscription_plan = 'business' WHERE id = auth.uid();
    RAISE EXCEPTION 'SECURITY: user upgraded their own plan';
  EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'ok: plan change blocked';
  END;
  BEGIN
    UPDATE profiles SET is_admin = true WHERE id = auth.uid();
    RAISE EXCEPTION 'SECURITY: user made themselves admin';
  EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'ok: admin change blocked';
  END;
  BEGIN
    UPDATE profiles SET subscription_end = now() + interval '10 years' WHERE id = auth.uid();
    RAISE EXCEPTION 'SECURITY: user extended their own subscription';
  EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'ok: subscription change blocked';
  END;
END $$;

-- blocked: writing payments
DO $$ BEGIN
  BEGIN
    INSERT INTO payments (user_id, provider, plan, amount, currency, status)
      VALUES (auth.uid(), 'paynow', 'pro', 5, 'USD', 'paid');
    RAISE EXCEPTION 'SECURITY: user inserted a paid payment';
  EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'ok: payment insert blocked';
  END;
END $$;

RESET ROLE;
SELECT 'old_read_days=' || old_read_days, subscription_plan, is_admin
  FROM profiles WHERE id = '11111111-1111-1111-1111-111111111111';
