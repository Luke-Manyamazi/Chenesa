from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from ..dependencies import get_current_user
from ..db.supabase import get_supabase
from ..plans import get_entitlements, get_profile

router = APIRouter()

VALID_OLD_READ_DAYS = {30, 90, 180, 365}


class KeepRuleIn(BaseModel):
    keyword:     str  = Field(..., min_length=1, max_length=200)
    match_field: str  = Field("all", pattern="^(subject|sender|all)$")


class ProfilePrefsIn(BaseModel):
    old_read_days: Optional[int] = Field(None, ge=30, le=365)
    auto_clean_enabled: Optional[bool] = None
    auto_clean_mode: Optional[str] = Field(None, pattern="^(safe|aggressive|smart)$")


@router.get("/profile")
async def get_profile_prefs(user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    data = get_profile(supabase, user_id)
    ent = get_entitlements(supabase, user_id, data)
    return {
        "email":               data.get("email"),
        "old_read_days":       data.get("old_read_days", 180),
        "subscription_plan":   ent.plan.key,
        "own_plan":            data.get("subscription_plan", "free"),
        "subscription_end":    data.get("subscription_end"),
        "subscription_provider": data.get("subscription_provider"),
        "auto_clean_enabled":  bool(data.get("auto_clean_enabled")),
        "auto_clean_mode":     data.get("auto_clean_mode") or "safe",
        "is_admin":            bool(data.get("is_admin")),
        "entitlements":        ent.as_dict(),
    }


@router.patch("/profile")
async def update_profile_prefs(body: ProfilePrefsIn, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    update: dict = {}
    if body.old_read_days is not None:
        if body.old_read_days not in VALID_OLD_READ_DAYS:
            raise HTTPException(status_code=400, detail=f"old_read_days must be one of {sorted(VALID_OLD_READ_DAYS)}")
        update["old_read_days"] = body.old_read_days
    if body.auto_clean_enabled is not None or body.auto_clean_mode is not None:
        ent = get_entitlements(supabase, user_id)
        if body.auto_clean_enabled and not ent.plan.auto_clean:
            raise HTTPException(status_code=403, detail="Automatic cleaning is on the Pro and Business plans.")
        if body.auto_clean_mode == "smart" and not ent.plan.allow_ai:
            raise HTTPException(status_code=403, detail="AI Smart Cleanup is on the Pro and Business plans.")
        if body.auto_clean_enabled is not None:
            update["auto_clean_enabled"] = body.auto_clean_enabled
        if body.auto_clean_mode is not None:
            update["auto_clean_mode"] = body.auto_clean_mode
    if update:
        supabase.table("profiles").update(update).eq("id", user_id).execute()
    return update


@router.get("/keep-rules")
async def list_keep_rules(user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    rows = supabase.table("keep_rules").select("*") \
        .eq("user_id", user_id).order("created_at").execute()
    return rows.data or []


@router.post("/keep-rules", status_code=201)
async def add_keep_rule(body: KeepRuleIn, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    # Limit to 50 rules per user
    count = supabase.table("keep_rules").select("id", count="exact") \
        .eq("user_id", user_id).execute()
    if (count.count or 0) >= 50:
        raise HTTPException(status_code=400, detail="Maximum 50 keep rules allowed")
    try:
        row = supabase.table("keep_rules").insert({
            "user_id":     user_id,
            "keyword":     body.keyword.strip(),
            "match_field": body.match_field,
        }).execute()
        return row.data[0]
    except Exception:
        raise HTTPException(status_code=409, detail="Rule already exists")


@router.delete("/keep-rules/{rule_id}", status_code=204)
async def delete_keep_rule(rule_id: str, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    supabase.table("keep_rules").delete() \
        .eq("id", rule_id).eq("user_id", user_id).execute()


@router.delete("/me")
async def delete_my_account(user_id: str = Depends(get_current_user)):
    """Delete the user's account and everything stored about them.

    Stops any PayFast subscription first, then deletes the auth user, which
    cascades to profile, mailboxes (and their encrypted tokens), runs, logs,
    analyses, payments and team data. Emails in the mailbox are not touched.
    """
    from ..config import get_settings
    from ..services import payfast
    supabase = get_supabase()
    s = get_settings()
    profile = get_profile(supabase, user_id)
    if profile.get("payfast_token"):
        await payfast.cancel_subscription(profile["payfast_token"], s.payfast_merchant_id,
                                          s.payfast_passphrase, s.payfast_sandbox)
    supabase.table("deleted_emails").delete().eq("user_id", user_id).execute()
    supabase.auth.admin.delete_user(user_id)
    return {"deleted": True}
