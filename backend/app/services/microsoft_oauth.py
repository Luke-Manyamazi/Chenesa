"""
"Sign in with Microsoft" for Outlook.com / Hotmail / Microsoft 365 mailboxes.

Personal Microsoft accounts can approve Chenesa themselves. In many companies
the IT admin must approve Mail.ReadWrite once for the whole organisation
(Microsoft's recommended consent policy blocks users from approving it).
`admin_consent_url()` gives the link to send to that admin.
"""
import time
import urllib.parse

import httpx

from src.accounts.microsoft import SCOPES
from ..config import get_settings

AUTHORIZE_URL = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize"
TOKEN_URL = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"


def is_configured() -> bool:
    s = get_settings()
    return bool(s.microsoft_client_id and s.microsoft_client_secret and s.microsoft_redirect_uri)


def get_auth_url(state: str) -> str:
    s = get_settings()
    q = {
        "client_id": s.microsoft_client_id,
        "response_type": "code",
        "redirect_uri": s.microsoft_redirect_uri,
        "response_mode": "query",
        "scope": SCOPES,
        "state": state,
        "prompt": "select_account",
    }
    return AUTHORIZE_URL.format(tenant=s.microsoft_tenant) + "?" + urllib.parse.urlencode(q)


def admin_consent_url(tenant: str = "organizations") -> str:
    s = get_settings()
    q = {
        "client_id": s.microsoft_client_id,
        "scope": "https://graph.microsoft.com/Mail.ReadWrite https://graph.microsoft.com/User.Read",
        # Same registered redirect URI; the callback recognises admin_consent=True
        "redirect_uri": s.microsoft_redirect_uri,
    }
    return f"https://login.microsoftonline.com/{tenant}/v2.0/adminconsent?" + urllib.parse.urlencode(q)


def exchange_code(code: str, http: httpx.Client | None = None) -> dict:
    s = get_settings()
    client = http or httpx.Client(timeout=20)
    resp = client.post(
        TOKEN_URL.format(tenant=s.microsoft_tenant),
        data={
            "client_id": s.microsoft_client_id,
            "client_secret": s.microsoft_client_secret,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": s.microsoft_redirect_uri,
            "scope": SCOPES,
        },
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Microsoft token exchange failed: {resp.text[:300]}")
    data = resp.json()
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token"),
        "expires_at": time.time() + int(data.get("expires_in", 3600)),
    }


def get_mailbox_address(access_token: str, http: httpx.Client | None = None) -> str:
    client = http or httpx.Client(timeout=20)
    resp = client.get(
        "https://graph.microsoft.com/v1.0/me?$select=mail,userPrincipalName",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    resp.raise_for_status()
    me = resp.json()
    return (me.get("mail") or me.get("userPrincipalName") or "").lower()
