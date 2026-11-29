"""
Paynow (Zimbabwe) — USD payments by EcoCash, OneMoney, or Visa/Mastercard
(including EcoCash and other virtual cards) on Paynow's hosted page.

Paynow has no automatic recurring billing, so each payment buys a fixed
period (monthly or annual). Chenesa reminds the customer to renew.

Uses Paynow's official Python SDK for request building and hashing.
Docs: https://developers.paynow.co.zw
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Optional

from ..config import get_settings

MOBILE_METHODS = {"ecocash", "onemoney"}
PAID_STATUSES = {"paid", "awaiting delivery", "delivered"}
FAILED_STATUSES = {"cancelled", "failed", "disputed", "refunded"}


@dataclass
class InitResult:
    ok: bool
    redirect_url: Optional[str] = None
    poll_url: Optional[str] = None
    instructions: Optional[str] = None
    error: Optional[str] = None


def is_configured() -> bool:
    s = get_settings()
    return bool(s.paynow_integration_id and s.paynow_integration_key)


def _client(result_url: str, return_url: str):
    from paynow import Paynow
    s = get_settings()
    return Paynow(s.paynow_integration_id, s.paynow_integration_key, return_url, result_url)


def normalise_phone(phone: str) -> str:
    """Paynow expects local format, e.g. 0771234567."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if digits.startswith("263"):
        digits = "0" + digits[3:]
    return digits


def initiate(reference: str, email: str, description: str, amount: float,
             method: str, phone: str, result_url: str, return_url: str) -> InitResult:
    s = get_settings()
    client = _client(result_url, return_url)
    auth_email = s.paynow_auth_email or email
    payment = client.create_payment(reference, auth_email)
    payment.add(description, round(float(amount), 2))
    try:
        if method in MOBILE_METHODS:
            resp = client.send_mobile(payment, normalise_phone(phone), method)
        else:
            resp = client.send(payment)
    except Exception as exc:  # network / hash errors
        return InitResult(ok=False, error=str(exc)[:200])
    if not getattr(resp, "success", False):
        return InitResult(ok=False, error=getattr(resp, "error", None) or "Paynow could not start this payment")
    return InitResult(
        ok=True,
        redirect_url=getattr(resp, "redirect_url", None),
        poll_url=getattr(resp, "poll_url", None),
        instructions=getattr(resp, "instructions", None),
    )


def compute_hash(fields: dict, integration_key: str) -> str:
    """Paynow hash: SHA512 of all values (in order, except `hash`) + key, uppercase."""
    out = "".join(str(v) for k, v in fields.items() if str(k).lower() != "hash")
    out += integration_key.lower()
    return hashlib.sha512(out.encode("utf-8")).hexdigest().upper()


def verify_hash(fields: dict) -> bool:
    key = get_settings().paynow_integration_key
    given = str(fields.get("hash") or "").upper()
    return bool(key and given) and given == compute_hash(fields, key)


def poll(poll_url: str) -> dict:
    """Ask Paynow for the latest status of a transaction (hash-verified)."""
    import httpx
    from urllib.parse import parse_qsl
    resp = httpx.post(poll_url, data={}, timeout=20)
    fields = dict(parse_qsl(resp.text, keep_blank_values=True))
    if not verify_hash(fields):
        return {"status": "unknown"}
    return fields
