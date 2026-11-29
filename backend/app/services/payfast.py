"""
PayFast (South Africa) — recurring monthly subscriptions charged in ZAR.
Accepts local and international Visa/Mastercard, Instant EFT and more.
Docs: https://developers.payfast.co.za/docs
"""
import hashlib
import urllib.parse
from collections import OrderedDict

PAYFAST_PROCESS_URL          = "https://www.payfast.co.za/eng/process"
PAYFAST_SANDBOX_PROCESS_URL  = "https://sandbox.payfast.co.za/eng/process"
PAYFAST_VALIDATE_URL         = "https://www.payfast.co.za/eng/query/validate"
PAYFAST_SANDBOX_VALIDATE_URL = "https://sandbox.payfast.co.za/eng/query/validate"
PAYFAST_API_BASE             = "https://api.payfast.co.za"

def zar_price(plan: str, settings) -> float:
    return {"pro": settings.payfast_pro_zar, "business": settings.payfast_business_zar}[plan]


def generate_signature(data: dict, passphrase: str = "") -> str:
    """MD5 signature over ordered key=urlencode(value) pairs."""
    parts = []
    for key, val in data.items():
        if val is not None and str(val).strip() != "":
            parts.append(f"{key}={urllib.parse.quote_plus(str(val).strip())}")
    param_string = "&".join(parts)
    if passphrase:
        param_string += f"&passphrase={urllib.parse.quote_plus(passphrase.strip())}"
    return hashlib.md5(param_string.encode()).hexdigest()


def build_checkout(
    payment_id: str,
    user_id: str,
    email: str,
    plan: str,
    amount: float,
    frontend_url: str,
    backend_url: str,
    merchant_id: str,
    merchant_key: str,
    passphrase: str = "",
    sandbox: bool = True,
) -> dict:
    """Return the PayFast form action + signed fields for a monthly subscription."""
    amt = f"{amount:.2f}"
    fields = OrderedDict([
        ("merchant_id",       merchant_id),
        ("merchant_key",      merchant_key),
        ("return_url",        f"{frontend_url}/billing/success?payment={payment_id}"),
        ("cancel_url",        f"{frontend_url}/billing/cancel"),
        ("notify_url",        f"{backend_url}/billing/payfast/itn"),
        ("email_address",     email),
        ("m_payment_id",      payment_id),
        ("amount",            amt),
        ("item_name",         f"Chenesa {plan.title()} (monthly)"),
        ("custom_str1",       user_id),
        ("custom_str2",       plan),
        ("subscription_type", "1"),
        ("recurring_amount",  amt),
        ("frequency",         "3"),   # monthly
        ("cycles",            "0"),   # until cancelled
    ])
    fields["signature"] = generate_signature(dict(fields), passphrase)
    return {
        "action": PAYFAST_SANDBOX_PROCESS_URL if sandbox else PAYFAST_PROCESS_URL,
        "fields": dict(fields),
    }


def signature_valid(post_data: dict, passphrase: str = "") -> bool:
    data_no_sig = {k: v for k, v in post_data.items() if k != "signature"}
    return post_data.get("signature") == generate_signature(data_no_sig, passphrase)


async def server_confirms(post_data: dict, sandbox: bool = True) -> bool:
    """Ask PayFast to confirm the ITN came from them."""
    import httpx
    data_no_sig = {k: v for k, v in post_data.items() if k != "signature"}
    url = PAYFAST_SANDBOX_VALIDATE_URL if sandbox else PAYFAST_VALIDATE_URL
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, data=data_no_sig)
        return resp.text.strip() == "VALID"
    except Exception:
        return False


def _api_signature_headers(merchant_id: str, passphrase: str = "") -> dict:
    from datetime import datetime, timezone
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    header_data = OrderedDict([("merchant-id", merchant_id), ("version", "v1"), ("timestamp", ts)])
    # API signatures sort keys alphabetically and include the passphrase as a field
    to_sign = dict(header_data)
    if passphrase:
        to_sign["passphrase"] = passphrase
    ordered = OrderedDict(sorted(to_sign.items()))
    sig = generate_signature(ordered)
    return {"merchant-id": merchant_id, "version": "v1", "timestamp": ts, "signature": sig}


async def cancel_subscription(token: str, merchant_id: str, passphrase: str = "", sandbox: bool = True) -> bool:
    import httpx
    url = f"{PAYFAST_API_BASE}/subscriptions/{token}/cancel"
    params = {"testing": "true"} if sandbox else {}
    headers = _api_signature_headers(merchant_id, passphrase)
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.put(url, headers=headers, params=params)
        return resp.status_code in (200, 204)
    except Exception:
        return False
