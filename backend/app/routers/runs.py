import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from ..dependencies import get_current_user
from ..db.supabase import get_supabase
from ..services.cleaning_service import run_for_account
from ..services.mailbox import build_mailbox
from ..plans import get_entitlements
from ..models.requests import TriggerRunRequest
from ..models.responses import RunOut, RunDetailOut

router = APIRouter()


@router.post("")
async def trigger_run(
    body: TriggerRunRequest,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user),
):
    supabase = get_supabase()
    cleanup_mode = body.cleanup_mode if body.cleanup_mode in ("safe", "aggressive", "smart") else "aggressive"

    acc = (
        supabase.table("email_accounts").select("id, email, type, enabled")
        .eq("id", body.account_id).eq("user_id", user_id).single().execute()
    )
    if not acc.data:
        raise HTTPException(status_code=404, detail="Mailbox not found")

    ent = get_entitlements(supabase, user_id)
    if cleanup_mode == "smart" and not ent.plan.allow_ai:
        raise HTTPException(status_code=403, detail="AI Smart Cleanup is on the Pro and Business plans.")
    if ent.emails_remaining <= 0:
        raise HTTPException(
            status_code=403,
            detail=f"You've used your {ent.plan.monthly_emails:,} emails for this month. "
                   "Upgrade for a bigger allowance.",
        )
    running = (
        supabase.table("cleaning_runs").select("id").eq("account_id", body.account_id)
        .eq("status", "running")
        .gte("started_at", (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat())
        .execute()
    )
    if running.data:
        raise HTTPException(status_code=409, detail="A cleanup is already running for this mailbox.")

    run_id = create_run(supabase, user_id, body.account_id, cleanup_mode, "manual")
    background_tasks.add_task(run_for_account, user_id, body.account_id, run_id, cleanup_mode)
    return {"run_id": run_id, "status": "running"}


def create_run(supabase, user_id: str, account_id: str, mode: str, trigger: str) -> str:
    run_id = str(uuid.uuid4())
    supabase.table("cleaning_runs").insert({
        "id": run_id,
        "user_id": user_id,
        "account_id": account_id,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "status": "running",
        "emails_fetched": 0,
        "emails_deleted": 0,
        "emails_kept": 0,
        "cleanup_mode": mode,
        "trigger": trigger,
    }).execute()
    return run_id


@router.get("", response_model=list[RunOut])
async def list_runs(user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    rows = (
        supabase.table("cleaning_runs")
        .select("*, email_accounts(email)")
        .eq("user_id", user_id)
        .order("started_at", desc=True)
        .limit(50)
        .execute()
    )
    result = []
    for r in (rows.data or []):
        result.append(RunOut(
            id=r["id"],
            trigger=r.get("trigger") or "manual",
            account_id=r["account_id"],
            account_email=(r.get("email_accounts") or {}).get("email"),
            started_at=r["started_at"],
            completed_at=r.get("completed_at"),
            emails_fetched=r.get("emails_fetched", 0),
            emails_deleted=r.get("emails_deleted", 0),
            emails_kept=r.get("emails_kept", 0),
            status=r["status"],
            error_message=r.get("error_message"),
        ))
    return result


@router.get("/{run_id}", response_model=RunDetailOut)
async def get_run(run_id: str, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    run = (
        supabase.table("cleaning_runs")
        .select("*, email_accounts(email)")
        .eq("id", run_id)
        .eq("user_id", user_id)
        .single()
        .execute()
    )
    if not run.data:
        raise HTTPException(status_code=404, detail="Run not found")
    r = run.data
    emails = (
        supabase.table("deleted_emails")
        .select("subject, sender, category, reasoning")
        .eq("run_id", run_id)
        .execute()
    )
    return RunDetailOut(
        id=r["id"],
        account_id=r["account_id"],
        account_email=(r.get("email_accounts") or {}).get("email"),
        started_at=r["started_at"],
        completed_at=r.get("completed_at"),
        emails_fetched=r.get("emails_fetched", 0),
        emails_deleted=r.get("emails_deleted", 0),
        emails_kept=r.get("emails_kept", 0),
        status=r["status"],
        error_message=r.get("error_message"),
        deleted_emails=emails.data or [],
    )


@router.post("/{run_id}/undo")
async def undo_run(run_id: str, user_id: str = Depends(get_current_user)):
    """Move every email from a run back to the inbox."""
    supabase = get_supabase()
    run = (
        supabase.table("cleaning_runs").select("*, email_accounts(*)")
        .eq("id", run_id).eq("user_id", user_id).single().execute()
    )
    if not run.data:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.data["status"] != "completed":
        raise HTTPException(status_code=400, detail="Only completed runs can be undone")
    acc = run.data.get("email_accounts")
    if not acc:
        raise HTTPException(status_code=400, detail="This mailbox has been removed")

    items = (
        supabase.table("deleted_emails").select("id, email_id, action")
        .eq("run_id", run_id).is_("restored_at", "null").execute()
    ).data or []
    if not items:
        raise HTTPException(status_code=400, detail="Nothing left to undo for this run")

    mb = build_mailbox(acc, supabase)

    def _do() -> dict:
        mb.connect()
        restored = errors = 0
        try:
            for action in ("trashed", "archived"):
                refs = [i["email_id"] for i in items if i["action"] == action and i.get("email_id")]
                if refs:
                    r, e = mb.restore(refs, action)
                    restored += r
                    errors += e
        finally:
            mb.close()
        return {"restored": restored, "errors": errors}

    result = await asyncio.to_thread(_do)
    if result["restored"]:
        supabase.table("deleted_emails").update(
            {"restored_at": datetime.now(timezone.utc).isoformat()}
        ).eq("run_id", run_id).execute()
    return result
