import json
import logging
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse

from ..config import get_settings
from ..db.supabase import get_supabase
from ..dependencies import get_current_user
from ..services import microsoft_oauth
from ..services.encryption import encrypt
from ..services.gmail_oauth import exchange_code, get_auth_url
from ..services.oauth_state import make_state, read_state
from .accounts import check_account_limit

router = APIRouter()
logger = logging.getLogger(__name__)


def _front(path: str, **params) -> RedirectResponse:
    q = ("?" + urllib.parse.urlencode(params)) if params else ""
    return RedirectResponse(url=f"{get_settings().frontend_url}{path}{q}", status_code=302)


def save_oauth_account(supabase, user_id: str, kind: str, email: str, token_data: dict) -> None:
    encrypted = encrypt(json.dumps(token_data))
    existing = supabase.table("email_accounts").select("id").eq("user_id", user_id).eq("email", email).execute()
    if existing.data:
        supabase.table("email_accounts").update({
            "type": kind, "encrypted_token": encrypted, "enabled": True, "last_error": None,
        }).eq("id", existing.data[0]["id"]).execute()
    else:
        supabase.table("email_accounts").insert({
            "user_id": user_id, "type": kind, "email": email,
            "encrypted_token": encrypted, "enabled": True,
        }).execute()


# ── Gmail ─────────────────────────────────────────────────────────────────────

@router.get("/gmail/url")
async def gmail_auth_url(user_id: str = Depends(get_current_user)):
    check_account_limit(get_supabase(), user_id)
    return {"url": get_auth_url(state=make_state(user_id))}


@router.get("/gmail/callback")
async def gmail_callback(code: str = Query(None), state: str = Query(""), error: str = Query(None)):
    if error:
        return _front("/accounts", error="gmail_cancelled")
    user_id = read_state(state)
    if not user_id or not code:
        return _front("/accounts", error="invalid_state")
    try:
        token_data = exchange_code(code, state=state)
        import google.oauth2.credentials
        from googleapiclient.discovery import build
        creds = google.oauth2.credentials.Credentials(
            token=token_data["token"], refresh_token=token_data.get("refresh_token"),
            token_uri=token_data.get("token_uri"), client_id=token_data.get("client_id"),
            client_secret=token_data.get("client_secret"),
        )
        email = build("gmail", "v1", credentials=creds, cache_discovery=False) \
            .users().getProfile(userId="me").execute()["emailAddress"].lower()
    except Exception as e:
        logger.error(f"Gmail connect failed: {e}")
        return _front("/accounts", error="gmail_failed")

    supabase = get_supabase()
    try:
        check_account_limit(supabase, user_id, email)
    except HTTPException:
        return _front("/accounts", error="plan_limit")
    save_oauth_account(supabase, user_id, "gmail", email, token_data)
    return _front("/accounts", connected=email)


# ── Microsoft (Outlook.com, Hotmail, Microsoft 365) ──────────────────────────

@router.get("/microsoft/url")
async def microsoft_auth_url(user_id: str = Depends(get_current_user)):
    if not microsoft_oauth.is_configured():
        raise HTTPException(status_code=503, detail="Microsoft sign-in is not set up yet.")
    check_account_limit(get_supabase(), user_id)
    return {"url": microsoft_oauth.get_auth_url(make_state(user_id))}


@router.get("/microsoft/admin-consent-url")
async def microsoft_admin_consent_url():
    """Public link a company's Microsoft 365 admin opens to approve Chenesa once."""
    if not microsoft_oauth.is_configured():
        raise HTTPException(status_code=503, detail="Microsoft sign-in is not set up yet.")
    return {"url": microsoft_oauth.admin_consent_url()}


@router.get("/microsoft/callback")
async def microsoft_callback(
    code: str = Query(None),
    state: str = Query(""),
    error: str = Query(None),
    error_description: str = Query(""),
    admin_consent: str = Query(None),
):
    if admin_consent:
        return _front("/accounts", microsoft_admin="approved" if admin_consent.lower() == "true" else "declined")
    if error:
        desc = error_description or ""
        needs_admin = any(code_ in desc for code_ in ("AADSTS65001", "AADSTS90094", "AADSTS90095")) \
            or "admin" in desc.lower()
        return _front("/accounts", error="microsoft_admin_required" if needs_admin else "microsoft_cancelled")
    user_id = read_state(state)
    if not user_id or not code:
        return _front("/accounts", error="invalid_state")
    try:
        tokens = microsoft_oauth.exchange_code(code)
        email = microsoft_oauth.get_mailbox_address(tokens["access_token"])
    except Exception as e:
        logger.error(f"Microsoft connect failed: {e}")
        return _front("/accounts", error="microsoft_failed")
    if not email:
        return _front("/accounts", error="microsoft_no_mailbox")

    supabase = get_supabase()
    try:
        check_account_limit(supabase, user_id, email)
    except HTTPException:
        return _front("/accounts", error="plan_limit")
    save_oauth_account(supabase, user_id, "microsoft", email, tokens)
    return _front("/accounts", connected=email)
