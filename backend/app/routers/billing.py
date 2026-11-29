"""
Billing — USD plans, paid two ways:

  South Africa (and cards anywhere):  PayFast, recurring monthly, charged in ZAR
  Zimbabwe:                           Paynow, USD — EcoCash, OneMoney, or
                                      Visa/Mastercard (incl. virtual cards);
                                      each payment buys 1 month or 12 months

Every checkout creates a row in `payments`; the provider's notification marks
it paid and extends the subscription. Handlers are idempotent.
"""
from __future__ import annotations

import asyncio
import calendar
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from loguru import logger
from pydantic import BaseModel, Field

from ..config import get_settings
from ..db.supabase import get_supabase
from ..dependencies import get_current_user
from ..plans import GRACE_DAYS, PLANS, _parse_ts, get_profile, own_plan
from ..services import payfast, paynow_gateway

router = APIRouter()


def add_months(dt: datetime, months: int) -> datetime:
    m = dt.month - 1 + months
    year, month = dt.year + m // 12, m % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def paynow_price(plan: str, period: str) -> float:
    p = PLANS[plan]
    return float(p.price_usd_annual if period == "annual" else p.price_usd_monthly)


# ── Pricing / options ─────────────────────────────────────────────────────────

@router.get("/options")
async def billing_options(country: Optional[str] = None):
    """Prices + payment methods. Public (used by the pricing page too)."""
    s = get_settings()
    plans = {
        k: {
            "name": p.name,
            "usd_monthly": p.price_usd_monthly,
            "usd_annual": p.price_usd_annual,
            "monthly_emails": p.monthly_emails,
            "max_accounts": p.max_accounts,
            "allow_ai": p.allow_ai,
            "auto_clean": p.auto_clean,
            "team_seats": p.team_seats,
        }
        for k, p in PLANS.items()
    }
    providers = []
    if paynow_gateway.is_configured():
        providers.append({
            "key": "paynow", "label": "Zimbabwe — EcoCash, OneMoney or card (USD)",
            "currency": "USD", "recurring": False, "periods": ["monthly", "annual"],
            "methods": ["ecocash", "onemoney", "card"],
            "prices": {k: {"monthly": paynow_price(k, "monthly"), "annual": paynow_price(k, "annual")}
                       for k in ("pro", "business")},
        })
    if s.payfast_merchant_id:
        providers.append({
            "key": "payfast", "label": "South Africa — card or Instant EFT (ZAR, renews monthly)",
            "currency": "ZAR", "recurring": True, "periods": ["monthly"],
            "methods": ["card"],
            "prices": {k: {"monthly": payfast.zar_price(k, s)} for k in ("pro", "business")},
        })
    preferred = "paynow" if (country or "").upper() == "ZW" else "payfast"
    return {"plans": plans, "providers": providers, "preferred": preferred}


# ── Checkout ──────────────────────────────────────────────────────────────────

class CheckoutRequest(BaseModel):
    plan: Literal["pro", "business"]
    provider: Literal["payfast", "paynow"]
    period: Literal["monthly", "annual"] = "monthly"
    method: Literal["ecocash", "onemoney", "card"] = "card"
    phone: Optional[str] = Field(None, max_length=20)


@router.post("/checkout")
async def create_checkout(body: CheckoutRequest, user_id: str = Depends(get_current_user)):
    s = get_settings()
    supabase = get_supabase()
    profile = get_profile(supabase, user_id)
    email = profile.get("email") or ""

    if body.provider == "payfast":
        if not s.payfast_merchant_id:
            raise HTTPException(503, "Card payments in South Africa are not set up yet.")
        if profile.get("payfast_token") and own_plan(profile) == body.plan:
            raise HTTPException(400, "You already have this plan.")
        amount = payfast.zar_price(body.plan, s)
        pay = supabase.table("payments").insert({
            "user_id": user_id, "provider": "payfast", "plan": body.plan, "period": "monthly",
            "method": "card", "amount": amount, "currency": "ZAR",
        }).execute().data[0]
        return {"kind": "form", **payfast.build_checkout(
            payment_id=pay["id"], user_id=user_id, email=email, plan=body.plan, amount=amount,
            frontend_url=s.frontend_url, backend_url=s.backend_url,
            merchant_id=s.payfast_merchant_id, merchant_key=s.payfast_merchant_key,
            passphrase=s.payfast_passphrase, sandbox=s.payfast_sandbox,
        ), "payment_id": pay["id"]}

    # Paynow
    if not paynow_gateway.is_configured():
        raise HTTPException(503, "Zimbabwe payments are not set up yet.")
    if body.method in paynow_gateway.MOBILE_METHODS:
        phone = paynow_gateway.normalise_phone(body.phone or "")
        if len(phone) != 10 or not phone.startswith("07"):
            raise HTTPException(400, "Enter your mobile number, e.g. 0771234567.")
    amount = paynow_price(body.plan, body.period)
    pay = supabase.table("payments").insert({
        "user_id": user_id, "provider": "paynow", "plan": body.plan, "period": body.period,
        "method": body.method, "amount": amount, "currency": "USD",
    }).execute().data[0]

    result = await asyncio.to_thread(
        paynow_gateway.initiate,
        pay["id"], email,
        f"Chenesa {PLANS[body.plan].name} ({body.period})", amount,
        body.method, body.phone or "",
        f"{s.backend_url}/billing/paynow/result",
        f"{s.frontend_url}/billing/success?payment={pay['id']}",
    )
    if not result.ok:
        supabase.table("payments").update({"status": "failed"}).eq("id", pay["id"]).execute()
        raise HTTPException(502, result.error or "Paynow could not start this payment.")
    supabase.table("payments").update({"poll_url": result.poll_url}).eq("id", pay["id"]).execute()
    if result.redirect_url and body.method == "card":
        return {"kind": "redirect", "url": result.redirect_url, "payment_id": pay["id"]}
    return {
        "kind": "mobile",
        "payment_id": pay["id"],
        "instructions": result.instructions
        or "Check your phone and enter your PIN to approve the payment.",
    }


# ── Applying a confirmed payment ──────────────────────────────────────────────

def apply_paid_payment(supabase, payment: dict, provider_ref: str | None = None,
                       payfast_token: str | None = None, now: datetime | None = None) -> bool:
    """Mark a payment paid and extend the subscription. Idempotent."""
    now = now or datetime.now(timezone.utc)
    if payment.get("status") == "paid":
        return False
    user_id, plan = payment["user_id"], payment["plan"]
    profile = get_profile(supabase, user_id)

    months = 12 if payment.get("period") == "annual" else 1
    current_end = _parse_ts(profile.get("subscription_end"))
    same_plan = own_plan(profile, now) == plan
    start = current_end if (same_plan and current_end and current_end > now) else now
    new_end = add_months(start, months)
    if payment.get("provider") == "payfast":
        new_end += timedelta(days=GRACE_DAYS)   # renewals land on the billing date

    supabase.table("payments").update({
        "status": "paid", "paid_at": now.isoformat(), "provider_ref": provider_ref,
    }).eq("id", payment["id"]).execute()

    update = {
        "subscription_plan": plan,
        "subscription_provider": payment.get("provider"),
        "subscription_end": new_end.isoformat(),
    }
    if not same_plan or not profile.get("subscription_start"):
        update["subscription_start"] = now.isoformat()
    if payfast_token:
        update["payfast_token"] = payfast_token
    supabase.table("profiles").update(update).eq("id", user_id).execute()
    logger.info(f"Payment {payment['id']} applied: {user_id} → {plan} until {new_end.date()}")
    return True


# ── PayFast ITN ───────────────────────────────────────────────────────────────

@router.post("/payfast/itn")
async def payfast_itn(request: Request):
    """PayFast posts here for the first payment and every monthly renewal.
    Always answer 200 so PayFast stops retrying, but act only on verified data."""
    s = get_settings()
    post = dict(await request.form())

    if not payfast.signature_valid(post, s.payfast_passphrase):
        return PlainTextResponse("invalid signature")
    if post.get("merchant_id") != s.payfast_merchant_id:
        return PlainTextResponse("wrong merchant")
    if not await payfast.server_confirms(post, s.payfast_sandbox):
        return PlainTextResponse("not confirmed")

    supabase = get_supabase()
    pay_id = post.get("m_payment_id", "")
    rows = supabase.table("payments").select("*").eq("id", pay_id).execute().data or []
    if not rows:
        return PlainTextResponse("unknown payment")
    payment = rows[0]
    status = (post.get("payment_status") or "").upper()
    token = post.get("token") or None

    if status == "COMPLETE":
        expected = float(payment["amount"])
        try:
            gross = float(post.get("amount_gross") or 0)
        except ValueError:
            gross = 0
        if abs(gross - expected) > 0.01:
            logger.warning(f"PayFast amount mismatch on {pay_id}: {gross} != {expected}")
            return PlainTextResponse("amount mismatch")
        if payment["status"] == "paid":
            # A monthly renewal re-uses the original m_payment_id: record a new payment
            payment = supabase.table("payments").insert({
                "user_id": payment["user_id"], "provider": "payfast", "plan": payment["plan"],
                "period": "monthly", "method": "card", "amount": expected, "currency": "ZAR",
            }).execute().data[0]
        apply_paid_payment(supabase, payment, post.get("pf_payment_id"), token)
    elif status in ("CANCELLED", "FAILED"):
        if payment["status"] == "pending":
            supabase.table("payments").update({"status": status.lower()}).eq("id", pay_id).execute()
        if status == "CANCELLED":
            # Keep access until the paid period ends; stop renewals.
            supabase.table("profiles").update({"payfast_token": None}) \
                .eq("id", payment["user_id"]).execute()
    return PlainTextResponse("ok")


# ── Paynow result URL + polling ───────────────────────────────────────────────

def handle_paynow_status(supabase, fields: dict) -> str:
    reference = fields.get("reference") or ""
    status = (fields.get("status") or "").lower()
    rows = supabase.table("payments").select("*").eq("id", reference).execute().data or []
    if not rows:
        return "unknown payment"
    payment = rows[0]
    if status in paynow_gateway.PAID_STATUSES:
        try:
            amount = float(fields.get("amount") or 0)
        except ValueError:
            amount = 0
        if abs(amount - float(payment["amount"])) > 0.01:
            logger.warning(f"Paynow amount mismatch on {reference}: {amount}")
            return "amount mismatch"
        apply_paid_payment(supabase, payment, fields.get("paynowreference"))
        return "paid"
    if status in paynow_gateway.FAILED_STATUSES and payment["status"] == "pending":
        supabase.table("payments").update({"status": "failed" if status != "cancelled" else "cancelled"}) \
            .eq("id", reference).execute()
        return status
    return "pending"


@router.post("/paynow/result")
async def paynow_result(request: Request):
    fields = dict(await request.form())
    if not paynow_gateway.verify_hash(fields):
        return JSONResponse({"ok": False, "reason": "hash mismatch"})
    return JSONResponse({"ok": True, "result": handle_paynow_status(get_supabase(), fields)})


@router.get("/payments/{payment_id}")
async def payment_status(payment_id: str, user_id: str = Depends(get_current_user)):
    """Used by the checkout screen while the customer approves on their phone."""
    supabase = get_supabase()
    rows = supabase.table("payments").select("*").eq("id", payment_id).eq("user_id", user_id).execute().data
    if not rows:
        raise HTTPException(404, "Payment not found")
    payment = rows[0]
    if payment["status"] == "pending" and payment["provider"] == "paynow" and payment.get("poll_url"):
        fields = await asyncio.to_thread(paynow_gateway.poll, payment["poll_url"])
        if fields.get("status") != "unknown":
            fields.setdefault("reference", payment_id)
            handle_paynow_status(supabase, fields)
            payment = supabase.table("payments").select("*").eq("id", payment_id).execute().data[0]
    return {"id": payment["id"], "status": payment["status"], "plan": payment["plan"]}


# ── Subscription status + cancel ──────────────────────────────────────────────

@router.get("/subscription")
async def get_subscription(user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    p = get_profile(supabase, user_id)
    payments = (
        supabase.table("payments").select("id, provider, plan, period, amount, currency, status, created_at, paid_at")
        .eq("user_id", user_id).order("created_at", desc=True).limit(20).execute().data or []
    )
    return {
        "plan": own_plan(p),
        "subscription_plan": p.get("subscription_plan", "free"),
        "subscription_end": p.get("subscription_end"),
        "provider": p.get("subscription_provider"),
        "auto_renews": bool(p.get("payfast_token")),
        "payments": payments,
    }


@router.post("/cancel")
async def cancel_user_subscription(user_id: str = Depends(get_current_user)):
    s = get_settings()
    supabase = get_supabase()
    p = get_profile(supabase, user_id)
    token = p.get("payfast_token")
    if token:
        ok = await payfast.cancel_subscription(token, s.payfast_merchant_id, s.payfast_passphrase, s.payfast_sandbox)
        if not ok:
            raise HTTPException(502, "PayFast could not cancel right now. Please try again.")
        supabase.table("profiles").update({"payfast_token": None}).eq("id", user_id).execute()
        return {"status": "cancelled", "access_until": p.get("subscription_end")}
    return {"status": "not_recurring", "access_until": p.get("subscription_end")}
