import asyncio

from fastapi import APIRouter, Depends, HTTPException
from ..dependencies import get_current_user
from ..db.supabase import get_supabase
from ..plans import get_entitlements
from ..services.encryption import encrypt
from ..models.requests import ConnectImapRequest, ToggleAccountRequest
from ..models.responses import AccountOut
from src.accounts.imap import ImapAccount, detect_imap_settings, is_microsoft_mailbox

router = APIRouter()


def check_account_limit(supabase, user_id: str, email: str | None = None) -> None:
    """Raise 403 when connecting another mailbox would exceed the plan."""
    ent = get_entitlements(supabase, user_id)
    rows = supabase.table("email_accounts").select("id, email").eq("user_id", user_id).execute().data or []
    if email and any((r.get("email") or "").lower() == email.lower() for r in rows):
        return  # reconnecting an existing mailbox is always allowed
    if len(rows) >= ent.plan.max_accounts:
        raise HTTPException(
            status_code=403,
            detail=f"Your {ent.plan.name} plan allows {ent.plan.max_accounts} mailbox"
                   f"{'es' if ent.plan.max_accounts != 1 else ''}. Upgrade to add more.",
        )


@router.get("", response_model=list[AccountOut])
async def list_accounts(user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    rows = (
        supabase.table("email_accounts")
        .select("id, email, type, enabled, imap_host, imap_port, created_at, last_error, last_auto_run_at")
        .eq("user_id", user_id).order("created_at").execute()
    )
    return rows.data or []


@router.get("/imap/detect")
async def detect(email: str, user_id: str = Depends(get_current_user)):
    host, port = detect_imap_settings(email)
    return {"imap_host": host, "imap_port": port, "use_microsoft": is_microsoft_mailbox(email)}


@router.post("/imap", response_model=AccountOut)
async def connect_imap(body: ConnectImapRequest, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    email = body.email.strip().lower()

    imap_host = (body.imap_host or "").strip()
    imap_port = body.imap_port or 993
    if not imap_host:
        imap_host, imap_port = detect_imap_settings(email)
    if is_microsoft_mailbox(email, imap_host):
        raise HTTPException(
            status_code=400,
            detail="Outlook, Hotmail and Microsoft 365 no longer accept app passwords. "
                   "Use 'Sign in with Microsoft' instead.",
        )
    if not imap_host:
        raise HTTPException(
            status_code=400,
            detail=f"We couldn't detect the mail server for {email}. Enter the IMAP server "
                   "(your email provider or IT person can tell you, e.g. mail.yourcompany.co.za).",
        )

    check_account_limit(supabase, user_id, email)

    # Verify the password works before saving it
    def _test() -> None:
        acct = ImapAccount(account_name=email, email_address=email, app_password=body.app_password,
                           imap_host=imap_host, imap_port=imap_port)
        try:
            acct.authenticate()
        finally:
            acct.close()

    try:
        await asyncio.to_thread(_test)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)[:300])

    encrypted = encrypt(body.app_password)
    existing = supabase.table("email_accounts").select("id").eq("user_id", user_id).eq("email", email).execute()
    if existing.data:
        row = supabase.table("email_accounts").update({
            "type": "imap", "encrypted_token": encrypted, "imap_host": imap_host,
            "imap_port": imap_port, "enabled": True, "last_error": None,
        }).eq("id", existing.data[0]["id"]).execute()
    else:
        row = supabase.table("email_accounts").insert({
            "user_id": user_id, "type": "imap", "email": email, "encrypted_token": encrypted,
            "imap_host": imap_host, "imap_port": imap_port, "enabled": True,
        }).execute()
    return row.data[0]


@router.patch("/{account_id}")
async def toggle_account(account_id: str, body: ToggleAccountRequest, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    supabase.table("email_accounts").update({"enabled": body.enabled}).eq("id", account_id).eq("user_id", user_id).execute()
    return {"ok": True}


@router.delete("/{account_id}")
async def delete_account(account_id: str, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    supabase.table("email_accounts").delete().eq("id", account_id).eq("user_id", user_id).execute()
    return {"ok": True}
