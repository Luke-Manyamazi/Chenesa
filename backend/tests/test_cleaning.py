"""Cleaning pipeline, monthly allowance, plan limits, undo — through the API."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

from src.utils.models import Email

from app.services import cleaning_service
from app.services.encryption import encrypt
from app.services.mailbox import Mailbox
from tests.conftest import OTHER, USER


def email(i, subject="Hello", read=True, days_old=1, headers=None, sender="friend@home.com"):
    return Email(
        id=f"m{i}", account_name="x", subject=subject, sender=sender,
        date=datetime.utcnow() - timedelta(days=days_old), is_read=read, snippet="",
        raw_headers={"message-id": f"<m{i}@x>", **(headers or {})},
    )


INBOX = [
    email(1, "Huge sale today", headers={"list-unsubscribe": "<mailto:u@shop.com>"}),
    email(2, "Someone liked your photo", sender="notify@facebookmail.com"),
    email(3, "Lunch on Friday?"),
    email(4, "Old receipt", days_old=400),
    email(5, "Your payslip for May", days_old=400),
    email(6, "Weekly digest", headers={"precedence": "bulk"}, sender="digest@boss.com"),
]


class FakeMailbox(Mailbox):
    kind = "imap"

    def __init__(self, emails):
        self.emails = emails
        self.trashed, self.archived, self.restored = [], [], []
        self.fetch_limit = None

    def connect(self): pass
    def close(self): pass

    def fetch(self, n):
        self.fetch_limit = n
        return self.emails[:n]

    def ref(self, e):
        return e.raw_headers["message-id"]

    def trash(self, es):
        self.trashed += [e.id for e in es]
        return es, 0

    def archive(self, es):
        self.archived += [e.id for e in es]
        return es, 0

    def restore(self, refs, action):
        self.restored.append((action, list(refs)))
        return len(refs), 0


def add_account(db, user=USER, email_addr="luke@yahoo.com", kind="imap"):
    return db.add("email_accounts", user_id=user, email=email_addr, type=kind,
                  encrypted_token=encrypt("pw"), imap_host="imap.mail.yahoo.com")


def run(db, mailbox, mode="aggressive", user=USER, account=None):
    acc = account or add_account(db, user)
    run_row = db.add("cleaning_runs", user_id=user, account_id=acc["id"], status="running",
                     started_at=datetime.now(timezone.utc).isoformat(), emails_fetched=0)
    result = asyncio.run(cleaning_service.run_for_account(user, acc["id"], run_row["id"], mode, mailbox=mailbox))
    return result, run_row["id"], acc


def test_keep_rules_payslips_and_modes_decide_correctly():
    aggressive = cleaning_service.decide(INBOX, [("boss.com", "sender")], 180, "aggressive", allow_ai=False)
    trashed = {e.id for e, _ in aggressive.trash}
    assert trashed == {"m1", "m2", "m4"}           # marketing, social, old read
    assert "m5" not in trashed                       # payslip is never cleaned
    assert "m6" not in trashed                       # keep rule protects boss.com
    safe = cleaning_service.decide(INBOX, [], 180, "safe", allow_ai=False)
    assert {e.id for e, _ in safe.archive} == {"m1", "m2", "m6"}   # newsletters archived, not trashed
    assert {e.id for e, _ in safe.trash} == set()                   # old mail left alone in safe mode


def test_run_logs_stable_refs_for_undo(db):
    mb = FakeMailbox(INBOX)
    result, run_id, _ = run(db, mb)
    assert result["actioned"] == 4 and result["fetched"] == 6
    logged = db.rows("deleted_emails")
    assert {r["email_id"] for r in logged} == {"<m1@x>", "<m2@x>", "<m4@x>", "<m6@x>"}
    run_row = next(r for r in db.rows("cleaning_runs") if r["id"] == run_id)
    assert run_row["status"] == "completed" and run_row["emails_deleted"] == 4


def test_free_plan_is_capped_by_monthly_allowance(db):
    acc = add_account(db)
    db.add("cleaning_runs", user_id=USER, account_id=acc["id"], status="completed",
           started_at=datetime.now(timezone.utc).isoformat(), emails_fetched=990)
    mb = FakeMailbox(INBOX * 10)
    run(db, mb, account=acc)
    assert mb.fetch_limit == 10   # 1,000 free emails/month − 990 used


def test_used_up_allowance_fails_the_run_without_touching_mail(db):
    acc = add_account(db)
    db.add("cleaning_runs", user_id=USER, account_id=acc["id"], status="completed",
           started_at=datetime.now(timezone.utc).isoformat(), emails_fetched=1000)
    mb = FakeMailbox(INBOX)
    result, run_id, _ = run(db, mb, account=acc)
    assert "allowance" in result["error"]
    assert mb.trashed == [] and mb.fetch_limit is None


def test_last_month_usage_does_not_count(db):
    acc = add_account(db)
    db.add("cleaning_runs", user_id=USER, account_id=acc["id"], status="completed",
           started_at="2020-01-15T00:00:00+00:00", emails_fetched=1000)
    mb = FakeMailbox(INBOX)
    run(db, mb, account=acc)
    assert mb.fetch_limit == 1000


def test_trigger_api_blocks_ai_on_free_and_when_allowance_is_used(client, db):
    acc = add_account(db)
    r = client.post("/runs", json={"account_id": acc["id"], "cleanup_mode": "smart"})
    assert r.status_code == 403 and "Pro" in r.json()["detail"]
    db.add("cleaning_runs", user_id=USER, account_id=acc["id"], status="completed",
           started_at=datetime.now(timezone.utc).isoformat(), emails_fetched=1000)
    r = client.post("/runs", json={"account_id": acc["id"]})
    assert r.status_code == 403 and "1,000" in r.json()["detail"]


def test_trigger_api_rejects_other_users_mailbox_and_parallel_runs(client, db, monkeypatch):
    other_acc = add_account(db, user=OTHER, email_addr="tari@yahoo.com")
    assert client.post("/runs", json={"account_id": other_acc["id"]}).status_code == 404

    async def noop(*a, **k):
        return {}
    monkeypatch.setattr("app.routers.runs.run_for_account", noop)
    acc = add_account(db)
    assert client.post("/runs", json={"account_id": acc["id"]}).status_code == 200
    db.rows("cleaning_runs")[-1]["status"] = "running"
    assert client.post("/runs", json={"account_id": acc["id"]}).status_code == 409


def test_undo_restores_only_unrestored_items(client, db, monkeypatch):
    mb = FakeMailbox(INBOX)
    _, run_id, acc = run(db, mb)
    monkeypatch.setattr("app.routers.runs.build_mailbox", lambda a, s=None: mb)
    r = client.post(f"/runs/{run_id}/undo")
    assert r.status_code == 200 and r.json() == {"restored": 4, "errors": 0}
    assert ("trashed", ["<m1@x>", "<m2@x>", "<m4@x>", "<m6@x>"]) in [(a, sorted(x)) for a, x in mb.restored]
    assert all(row["restored_at"] for row in db.rows("deleted_emails"))
    assert client.post(f"/runs/{run_id}/undo").status_code == 400   # nothing left


def test_mailbox_limit_per_plan(client, db, monkeypatch):
    monkeypatch.setattr("app.routers.accounts.ImapAccount.authenticate", lambda self: None)
    body = {"email": "one@yahoo.com", "app_password": "pw"}
    assert client.post("/accounts/imap", json=body).status_code == 200
    r = client.post("/accounts/imap", json={"email": "two@yahoo.com", "app_password": "pw"})
    assert r.status_code == 403 and "Free plan allows 1 mailbox" in r.json()["detail"]
    # reconnecting the same mailbox is allowed
    assert client.post("/accounts/imap", json=body).status_code == 200
    db.rows("profiles")[0]["subscription_plan"] = "pro"
    assert client.post("/accounts/imap", json={"email": "two@yahoo.com", "app_password": "pw"}).status_code == 200


def test_outlook_addresses_must_use_microsoft_sign_in(client):
    r = client.post("/accounts/imap", json={"email": "me@hotmail.com", "app_password": "pw"})
    assert r.status_code == 400 and "Sign in with Microsoft" in r.json()["detail"]
    r = client.post("/accounts/imap", json={"email": "me@company.co.za", "app_password": "pw",
                                            "imap_host": "outlook.office365.com"})
    assert r.status_code == 400


def test_wrong_imap_password_is_not_saved(client, db, monkeypatch):
    def fail(self):
        raise ConnectionError("Login failed for x. Check the app password")
    monkeypatch.setattr("app.routers.accounts.ImapAccount.authenticate", fail)
    r = client.post("/accounts/imap", json={"email": "one@yahoo.com", "app_password": "bad"})
    assert r.status_code == 400 and "app password" in r.json()["detail"]
    assert db.rows("email_accounts") == []


def test_tokens_are_encrypted_at_rest(client, db, monkeypatch):
    monkeypatch.setattr("app.routers.accounts.ImapAccount.authenticate", lambda self: None)
    client.post("/accounts/imap", json={"email": "one@yahoo.com", "app_password": "s3cret-pass"})
    stored = db.rows("email_accounts")[0]["encrypted_token"]
    assert "s3cret" not in stored and "s3cret" not in json.dumps(client.get("/accounts").json())
