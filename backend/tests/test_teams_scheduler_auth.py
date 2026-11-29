"""Teams, the auto-clean scheduler, sign-in callbacks, settings and admin."""
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from app.plans import get_entitlements
from app.services.encryption import decrypt, encrypt
from app.services.oauth_state import make_state, read_state
from tests.conftest import OTHER, USER

FUTURE = (datetime.now(timezone.utc) + timedelta(days=20)).isoformat()


def set_plan(db, uid, plan, end=FUTURE):
    p = next(p for p in db.rows("profiles") if p["id"] == uid)
    p.update(subscription_plan=plan, subscription_end=end)
    return p


# ── Teams ─────────────────────────────────────────────────────────────────────

def test_team_invite_needs_business_and_respects_seats(client, db):
    assert client.post("/team/invite", json={"email": "a@x.com"}).status_code == 403
    set_plan(db, USER, "business")
    for i in range(4):
        assert client.post("/team/invite", json={"email": f"p{i}@x.com"}).status_code == 200
    r = client.post("/team/invite", json={"email": "p9@x.com"})
    assert r.status_code == 403 and "5 people" in r.json()["detail"]
    assert client.post("/team/invite", json={"email": "p1@x.com"}).status_code == 409
    assert db.auth.admin.invited[:1] == ["p0@x.com"]


def test_member_accepts_and_inherits_business_until_owner_lapses(client, db):
    set_plan(db, USER, "business")
    client.post("/team/invite", json={"email": "tari@example.com"})
    client.as_user(OTHER)
    team = client.get("/team").json()
    assert team["invites"][0]["owner_email"] == "luke@example.com"
    assert client.post(f"/team/accept/{team['invites'][0]['id']}").status_code == 200
    ent = get_entitlements(db, OTHER)
    assert ent.plan.key == "business" and ent.source == "team"
    assert client.get("/team").json()["membership"]["active"] is True

    set_plan(db, USER, "business", end=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat())
    assert get_entitlements(db, OTHER).plan.key == "free"


def test_owner_sees_member_usage_and_can_remove(client, db):
    set_plan(db, USER, "business")
    client.post("/team/invite", json={"email": "tari@example.com"})
    client.as_user(OTHER)
    inv = client.get("/team").json()["invites"][0]["id"]
    client.post(f"/team/accept/{inv}")
    acc = db.add("email_accounts", user_id=OTHER, email="tari@yahoo.com", type="imap", encrypted_token="x")
    db.add("cleaning_runs", user_id=OTHER, account_id=acc["id"], status="completed",
           started_at=datetime.now(timezone.utc).isoformat(), emails_fetched=321)
    client.as_user(USER)
    members = client.get("/team").json()["owner"]["members"]
    assert members[0]["emails_used_this_month"] == 321 and members[0]["mailboxes"] == 1
    assert client.delete(f"/team/members/{members[0]['id']}").status_code == 200
    assert get_entitlements(db, OTHER).plan.key == "free"


def test_cannot_accept_someone_elses_invite(client, db):
    set_plan(db, USER, "business")
    inv = client.post("/team/invite", json={"email": "someone@else.com"}).json()
    client.as_user(OTHER)
    assert client.post(f"/team/accept/{inv['id']}").status_code == 404


# ── Scheduler ─────────────────────────────────────────────────────────────────

def test_tick_requires_secret(client):
    assert client.post("/internal/tick").status_code == 401
    assert client.post("/internal/tick", headers={"X-Scheduler-Secret": "nope"}).status_code == 401


def test_tick_auto_cleans_due_mailboxes_only(client, db, monkeypatch):
    executed = []

    async def fake_run(user_id, account_id, run_id, mode="safe", mailbox=None):
        executed.append((user_id, account_id, mode))
        return {"fetched": 0}
    monkeypatch.setattr("app.routers.internal.run_for_account", fake_run)

    p = set_plan(db, USER, "pro")
    p.update(auto_clean_enabled=True, auto_clean_mode="aggressive")
    due = db.add("email_accounts", user_id=USER, email="a@yahoo.com", type="imap", encrypted_token="x")
    recent = db.add("email_accounts", user_id=USER, email="b@yahoo.com", type="imap", encrypted_token="x",
                    last_auto_run_at=datetime.now(timezone.utc).isoformat())
    db.add("email_accounts", user_id=USER, email="c@yahoo.com", type="imap", encrypted_token="x", enabled=False)
    # a free user who switched it on earlier is skipped
    q = next(p for p in db.rows("profiles") if p["id"] == OTHER)
    q["auto_clean_enabled"] = True
    db.add("email_accounts", user_id=OTHER, email="t@yahoo.com", type="imap", encrypted_token="x")

    r = client.post("/internal/tick", headers={"X-Scheduler-Secret": "tick-secret"})
    assert r.status_code == 200 and r.json()["auto_runs"] == 1
    assert executed == [(USER, due["id"], "aggressive")]
    assert next(a for a in db.rows("email_accounts") if a["id"] == recent["id"])["last_auto_run_at"]
    assert db.rows("cleaning_runs")[0]["trigger"] == "scheduled"


def test_tick_expires_lapsed_subscriptions(client, db):
    p = set_plan(db, USER, "pro", end=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat())
    p.update(auto_clean_enabled=True, payfast_token="tok")
    r = client.post("/internal/tick", headers={"X-Scheduler-Secret": "tick-secret"}).json()
    assert r["expired"] == 1
    assert p["subscription_plan"] == "free" and p["auto_clean_enabled"] is False and p["payfast_token"] is None


def test_auto_clean_toggle_is_a_paid_feature(client, db):
    r = client.patch("/settings/profile", json={"auto_clean_enabled": True})
    assert r.status_code == 403
    set_plan(db, USER, "pro")
    assert client.patch("/settings/profile", json={"auto_clean_enabled": True, "auto_clean_mode": "smart"}).status_code == 200
    prefs = client.get("/settings/profile").json()
    assert prefs["auto_clean_enabled"] and prefs["entitlements"]["monthly_emails"] == 25000


# ── Sign-in ───────────────────────────────────────────────────────────────────

def test_oauth_state_is_signed_and_expires():
    s = make_state(USER)
    assert read_state(s) == USER
    assert read_state(s.replace(USER, OTHER)) is None            # can't swap the user
    assert read_state(USER) is None                               # old raw-user_id style rejected
    assert read_state(make_state(USER, now=time.time() - 3600)) is None


def test_microsoft_callback_saves_encrypted_mailbox(client, db, monkeypatch):
    monkeypatch.setattr("app.routers.auth.microsoft_oauth.exchange_code",
                        lambda code: {"access_token": "AT", "refresh_token": "RT", "expires_at": 1})
    monkeypatch.setattr("app.routers.auth.microsoft_oauth.get_mailbox_address", lambda at: "luke@contoso.co.za")
    r = client.get("/auth/microsoft/callback", params={"code": "c", "state": make_state(USER)},
                   follow_redirects=False)
    assert r.status_code == 302 and "connected=luke%40contoso.co.za" in r.headers["location"]
    acc = db.rows("email_accounts")[0]
    assert acc["type"] == "microsoft" and acc["user_id"] == USER
    assert '"refresh_token": "RT"' in decrypt(acc["encrypted_token"])


def test_microsoft_callback_rejects_forged_state_and_explains_admin_consent(client, db):
    r = client.get("/auth/microsoft/callback", params={"code": "c", "state": USER}, follow_redirects=False)
    assert "error=invalid_state" in r.headers["location"] and db.rows("email_accounts") == []
    r = client.get("/auth/microsoft/callback", params={
        "error": "access_denied",
        "error_description": "AADSTS65001: The user or administrator has not consented"},
        follow_redirects=False)
    assert "error=microsoft_admin_required" in r.headers["location"]
    r = client.get("/auth/microsoft/callback", params={"admin_consent": "True"}, follow_redirects=False)
    assert "microsoft_admin=approved" in r.headers["location"]


def test_microsoft_urls(client):
    url = client.get("/auth/microsoft/url").json()["url"]
    q = parse_qs(urlparse(url).query)
    assert "Mail.ReadWrite" in q["scope"][0] and "offline_access" in q["scope"][0]
    assert read_state(q["state"][0]) == USER
    admin = client.get("/auth/microsoft/admin-consent-url").json()["url"]
    assert "/organizations/v2.0/adminconsent" in admin and "client_id=ms-client" in admin


def test_connect_blocked_when_plan_is_full(client, db):
    db.add("email_accounts", user_id=USER, email="a@yahoo.com", type="imap", encrypted_token=encrypt("x"))
    assert client.get("/auth/microsoft/url").status_code == 403


# ── Delete my data + admin ────────────────────────────────────────────────────

def test_delete_my_account_removes_everything(client, db):
    acc = db.add("email_accounts", user_id=USER, email="a@yahoo.com", type="imap", encrypted_token="x")
    run = db.add("cleaning_runs", user_id=USER, account_id=acc["id"], status="completed", started_at="2026-01-01")
    db.add("deleted_emails", run_id=run["id"], user_id=USER, account_id=acc["id"], email_id="<a@x>")
    assert client.delete("/settings/me").json() == {"deleted": True}
    assert USER in db.auth.admin.deleted
    for table in ("profiles", "email_accounts", "cleaning_runs", "deleted_emails"):
        assert all(r.get("user_id", r.get("id")) != USER for r in db.rows(table)), table


def test_admin_routes_need_admin_and_can_comp_a_plan(client, db):
    assert client.get("/admin/overview").status_code == 403
    next(p for p in db.rows("profiles") if p["id"] == USER)["is_admin"] = True
    db.add("payments", user_id=OTHER, provider="paynow", plan="pro", amount=5, currency="USD",
           status="paid", paid_at=datetime.now(timezone.utc).isoformat())
    o = client.get("/admin/overview").json()
    assert o["revenue_this_month"] == {"USD": 5.0}
    assert client.patch(f"/admin/users/{OTHER}/plan", json={"plan": "business", "days": 30}).status_code == 200
    assert get_entitlements(db, OTHER).plan.key == "business"
    assert client.patch(f"/admin/users/{OTHER}/plan", json={"plan": "basic"}).status_code == 400
