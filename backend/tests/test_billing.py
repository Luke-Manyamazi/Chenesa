"""Billing: PayFast (ZAR, recurring) and Paynow (USD, EcoCash/OneMoney/card)."""
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

import pytest

from app.plans import own_plan
from app.routers.billing import add_months
from app.services import payfast, paynow_gateway
from tests.conftest import USER

PASS = "jt7NOE43FZPn"


def profile(db, uid=USER):
    return next(p for p in db.rows("profiles") if p["id"] == uid)


# ── Options ───────────────────────────────────────────────────────────────────

def test_options_show_usd_plans_and_both_gateways(client):
    r = client.get("/billing/options?country=ZW").json()
    assert r["plans"]["pro"]["usd_monthly"] == 5 and r["plans"]["business"]["usd_monthly"] == 15
    assert r["plans"]["free"]["monthly_emails"] == 1000
    assert r["preferred"] == "paynow"
    keys = {p["key"]: p for p in r["providers"]}
    assert keys["paynow"]["methods"] == ["ecocash", "onemoney", "card"]
    assert keys["paynow"]["prices"]["pro"] == {"monthly": 5.0, "annual": 50.0}
    assert keys["payfast"]["currency"] == "ZAR" and keys["payfast"]["prices"]["pro"]["monthly"] == 95
    assert client.get("/billing/options?country=ZA").json()["preferred"] == "payfast"


# ── PayFast ───────────────────────────────────────────────────────────────────

def payfast_checkout(client, plan="pro"):
    r = client.post("/billing/checkout", json={"plan": plan, "provider": "payfast"})
    assert r.status_code == 200, r.text
    return r.json()


def itn(fields_from_checkout, status="COMPLETE", amount=None, token="tok-123", **extra):
    f = fields_from_checkout["fields"]
    post = OrderedDict([
        ("m_payment_id", f["m_payment_id"]),
        ("pf_payment_id", "1089250"),
        ("payment_status", status),
        ("item_name", f["item_name"]),
        ("amount_gross", amount or f["amount"]),
        ("amount_fee", "-2.19"),
        ("amount_net", "92.81"),
        ("custom_str1", f["custom_str1"]),
        ("custom_str2", f["custom_str2"]),
        ("email_address", f["email_address"]),
        ("merchant_id", "10000100"),
        ("token", token),
    ])
    post.update(extra)
    post["signature"] = payfast.generate_signature(dict(post), PASS)
    return post


@pytest.fixture
def payfast_confirms(monkeypatch):
    async def ok(post, sandbox=True):
        return True
    monkeypatch.setattr("app.routers.billing.payfast.server_confirms", ok)


def test_payfast_checkout_is_signed_monthly_in_zar(client, db):
    c = payfast_checkout(client)
    f = c["fields"]
    assert c["action"].startswith("https://sandbox.payfast.co.za")
    assert f["amount"] == "95.00" and f["recurring_amount"] == "95.00" and f["frequency"] == "3"
    assert f["notify_url"] == "https://api.chenesa.test/billing/payfast/itn"
    sig = f.pop("signature")
    assert sig == payfast.generate_signature(f, PASS)
    assert db.rows("payments")[0]["currency"] == "ZAR"


def test_payfast_itn_activates_plan(client, db, payfast_confirms):
    c = payfast_checkout(client)
    r = client.post("/billing/payfast/itn", data=itn(c))
    assert r.text == "ok"
    p = profile(db)
    assert p["subscription_plan"] == "pro" and p["payfast_token"] == "tok-123"
    end = datetime.fromisoformat(p["subscription_end"])
    assert timedelta(days=30) < end - datetime.now(timezone.utc) < timedelta(days=35)
    assert db.rows("payments")[0]["status"] == "paid"


def test_payfast_itn_rejects_tampering(client, db, payfast_confirms):
    c = payfast_checkout(client)
    bad = itn(c)
    bad["amount_gross"] = "1.00"            # changed after signing
    assert client.post("/billing/payfast/itn", data=bad).text == "invalid signature"
    assert client.post("/billing/payfast/itn", data=itn(c, amount="1.00")).text == "amount mismatch"
    wrong_merchant = itn(c, merchant_id="999")
    assert client.post("/billing/payfast/itn", data=wrong_merchant).text == "wrong merchant"
    assert own_plan(profile(db)) == "free"


def test_payfast_itn_not_confirmed_by_server_is_ignored(client, db, monkeypatch):
    async def no(post, sandbox=True):
        return False
    monkeypatch.setattr("app.routers.billing.payfast.server_confirms", no)
    c = payfast_checkout(client)
    assert client.post("/billing/payfast/itn", data=itn(c)).text == "not confirmed"
    assert own_plan(profile(db)) == "free"


def test_payfast_monthly_renewal_extends_and_logs_new_payment(client, db, payfast_confirms):
    c = payfast_checkout(client)
    client.post("/billing/payfast/itn", data=itn(c))
    first_end = datetime.fromisoformat(profile(db)["subscription_end"])
    client.post("/billing/payfast/itn", data=itn(c))        # next month's ITN, same m_payment_id
    assert len([p for p in db.rows("payments") if p["status"] == "paid"]) == 2
    assert datetime.fromisoformat(profile(db)["subscription_end"]) > first_end + timedelta(days=27)


def test_payfast_cancel_keeps_access_until_period_end(client, db, payfast_confirms, monkeypatch):
    c = payfast_checkout(client)
    client.post("/billing/payfast/itn", data=itn(c))

    async def cancelled(*a, **k):
        return True
    monkeypatch.setattr("app.routers.billing.payfast.cancel_subscription", cancelled)
    r = client.post("/billing/cancel").json()
    assert r["status"] == "cancelled"
    p = profile(db)
    assert p["payfast_token"] is None and own_plan(p) == "pro"


# ── Paynow ────────────────────────────────────────────────────────────────────

def paynow_post(reference, amount="5.00", status="Paid"):
    fields = OrderedDict([
        ("reference", reference),
        ("paynowreference", "778899"),
        ("amount", amount),
        ("status", status),
        ("pollurl", "https://www.paynow.co.zw/Interface/CheckPayment/?guid=abc"),
    ])
    fields["hash"] = paynow_gateway.compute_hash(fields, "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977")
    return fields


@pytest.fixture
def paynow_ok(monkeypatch):
    calls = []

    def fake_initiate(ref, email, desc, amount, method, phone, result_url, return_url):
        calls.append(dict(ref=ref, amount=amount, method=method, phone=phone, result_url=result_url))
        if method == "card":
            return paynow_gateway.InitResult(ok=True, redirect_url="https://www.paynow.co.zw/Payment/x",
                                             poll_url="https://poll")
        return paynow_gateway.InitResult(ok=True, poll_url="https://poll", instructions="Dial *151#")
    monkeypatch.setattr("app.routers.billing.paynow_gateway.initiate", fake_initiate)
    return calls


def test_hash_matches_official_sdk():
    from paynow import Paynow
    sdk = Paynow("1201", "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977", "r", "r")
    fields = paynow_post("abc")
    assert fields["hash"] == sdk._Paynow__hash(fields, "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977")


def test_ecocash_checkout_then_result_activates_plan(client, db, paynow_ok):
    r = client.post("/billing/checkout", json={"plan": "pro", "provider": "paynow",
                                               "method": "ecocash", "phone": "+263 77 123 4567"})
    assert r.status_code == 200 and r.json()["kind"] == "mobile"
    assert paynow_ok[0]["amount"] == 5.0 and paynow_ok[0]["result_url"].endswith("/billing/paynow/result")
    pay_id = r.json()["payment_id"]
    res = client.post("/billing/paynow/result", data=paynow_post(pay_id)).json()
    assert res == {"ok": True, "result": "paid"}
    p = profile(db)
    assert p["subscription_plan"] == "pro" and p["subscription_provider"] == "paynow"
    # idempotent: a second notification changes nothing
    end = p["subscription_end"]
    client.post("/billing/paynow/result", data=paynow_post(pay_id))
    assert profile(db)["subscription_end"] == end


def test_card_checkout_redirects_to_paynow(client, paynow_ok):
    r = client.post("/billing/checkout", json={"plan": "business", "provider": "paynow",
                                               "method": "card", "period": "annual"}).json()
    assert r["kind"] == "redirect" and r["url"].startswith("https://www.paynow.co.zw")
    assert paynow_ok[0]["amount"] == 150.0


def test_annual_paynow_gives_twelve_months(client, db, paynow_ok):
    r = client.post("/billing/checkout", json={"plan": "pro", "provider": "paynow", "method": "onemoney",
                                               "phone": "0711234567", "period": "annual"}).json()
    client.post("/billing/paynow/result", data=paynow_post(r["payment_id"], amount="50.00"))
    end = datetime.fromisoformat(profile(db)["subscription_end"])
    assert timedelta(days=360) < end - datetime.now(timezone.utc) < timedelta(days=367)


def test_paynow_rejects_bad_hash_wrong_amount_and_bad_phone(client, db, paynow_ok):
    r = client.post("/billing/checkout", json={"plan": "pro", "provider": "paynow", "method": "ecocash",
                                               "phone": "12345"})
    assert r.status_code == 400
    pay_id = client.post("/billing/checkout", json={"plan": "pro", "provider": "paynow", "method": "ecocash",
                                                    "phone": "0771234567"}).json()["payment_id"]
    forged = paynow_post(pay_id)
    forged["hash"] = "0" * 128
    assert client.post("/billing/paynow/result", data=forged).json()["ok"] is False
    assert client.post("/billing/paynow/result", data=paynow_post(pay_id, amount="0.50")).json()["result"] == "amount mismatch"
    assert own_plan(profile(db)) == "free"


def test_paying_again_before_expiry_stacks_time(client, db, paynow_ok):
    for _ in range(2):
        pid = client.post("/billing/checkout", json={"plan": "pro", "provider": "paynow", "method": "ecocash",
                                                     "phone": "0771234567"}).json()["payment_id"]
        client.post("/billing/paynow/result", data=paynow_post(pid))
    end = datetime.fromisoformat(profile(db)["subscription_end"])
    assert end - datetime.now(timezone.utc) > timedelta(days=58)


def test_cancelled_ecocash_marks_payment_cancelled(client, db, paynow_ok):
    pid = client.post("/billing/checkout", json={"plan": "pro", "provider": "paynow", "method": "ecocash",
                                                 "phone": "0771234567"}).json()["payment_id"]
    client.post("/billing/paynow/result", data=paynow_post(pid, status="Cancelled"))
    assert db.rows("payments")[0]["status"] == "cancelled" and own_plan(profile(db)) == "free"


def test_payment_status_polls_paynow(client, db, paynow_ok, monkeypatch):
    pid = client.post("/billing/checkout", json={"plan": "pro", "provider": "paynow", "method": "ecocash",
                                                 "phone": "0771234567"}).json()["payment_id"]
    monkeypatch.setattr("app.routers.billing.paynow_gateway.poll", lambda url: paynow_post(pid))
    assert client.get(f"/billing/payments/{pid}").json()["status"] == "paid"


def test_expiry_and_month_arithmetic():
    assert add_months(datetime(2026, 1, 31, tzinfo=timezone.utc), 1).day == 28
    assert add_months(datetime(2026, 12, 5, tzinfo=timezone.utc), 1).year == 2027
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    assert own_plan({"subscription_plan": "business", "subscription_end": past}) == "free"
    assert own_plan({"subscription_plan": "business", "subscription_end": None}) == "business"
