"""
Internal jobs, called by the GitHub Actions scheduler every hour with the
shared X-Scheduler-Secret header.

/internal/tick does three things:
  1. Auto-clean: every enabled mailbox of every Pro/Business user who turned
     on automatic cleaning, at most once every 6 hours
  2. Paynow: re-check payments still pending after 2 minutes (in case the
     result notification was missed)
  3. Expiry: move users whose paid period ended back to Free
"""
import asyncio
import hmac
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException
from loguru import logger

from ..config import get_settings
from ..db.supabase import get_supabase
from ..plans import AUTO_CLEAN_INTERVAL_HOURS, _parse_ts, get_entitlements, own_plan
from ..services import paynow_gateway
from ..services.cleaning_service import run_for_account
from .billing import handle_paynow_status
from .runs import create_run

router = APIRouter()
MAX_RUNS_PER_TICK = 50


def _check_secret(secret: str | None) -> None:
    expected = get_settings().scheduler_secret
    if not expected or not secret or not hmac.compare_digest(secret, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


async def auto_clean(supabase, now: datetime) -> list[dict]:
    """Create the due runs. Returns [{run_id, user_id, account_id, mode}]."""
    started = []
    users = supabase.table("profiles").select("*").eq("auto_clean_enabled", True).execute().data or []
    cutoff = now - timedelta(hours=AUTO_CLEAN_INTERVAL_HOURS)
    for profile in users:
        ent = get_entitlements(supabase, profile["id"], profile)
        if not ent.plan.auto_clean or ent.emails_remaining <= 0:
            continue
        mode = profile.get("auto_clean_mode") or "safe"
        if mode == "smart" and not ent.plan.allow_ai:
            mode = "safe"
        accounts = supabase.table("email_accounts").select("*").eq("user_id", profile["id"]) \
            .eq("enabled", True).execute().data or []
        for acc in accounts:
            last = _parse_ts(acc.get("last_auto_run_at"))
            if last and last > cutoff:
                continue
            if len(started) >= MAX_RUNS_PER_TICK:
                return started
            supabase.table("email_accounts").update({"last_auto_run_at": now.isoformat()}) \
                .eq("id", acc["id"]).execute()
            run_id = create_run(supabase, profile["id"], acc["id"], mode, "scheduled")
            started.append({"run_id": run_id, "user_id": profile["id"], "account_id": acc["id"], "mode": mode})
    return started


async def execute_runs(runs: list[dict]) -> None:
    """Run scheduled cleanups one after another (keeps memory and API use low)."""
    for r in runs:
        await run_for_account(r["user_id"], r["account_id"], r["run_id"], r["mode"])


async def recheck_paynow(supabase, now: datetime) -> int:
    pending = supabase.table("payments").select("*").eq("provider", "paynow").eq("status", "pending") \
        .lte("created_at", (now - timedelta(minutes=2)).isoformat()) \
        .gte("created_at", (now - timedelta(days=2)).isoformat()).execute().data or []
    checked = 0
    for p in pending:
        if not p.get("poll_url"):
            continue
        fields = await asyncio.to_thread(paynow_gateway.poll, p["poll_url"])
        if fields.get("status") != "unknown":
            fields.setdefault("reference", p["id"])
            handle_paynow_status(supabase, fields)
        checked += 1
    return checked


def expire_subscriptions(supabase, now: datetime) -> int:
    rows = supabase.table("profiles").select("id, subscription_plan, subscription_end") \
        .neq("subscription_plan", "free").lt("subscription_end", now.isoformat()).execute().data or []
    expired = 0
    for p in rows:
        if own_plan(p, now) == "free":
            supabase.table("profiles").update({
                "subscription_plan": "free", "payfast_token": None, "auto_clean_enabled": False,
            }).eq("id", p["id"]).execute()
            expired += 1
    return expired


@router.post("/tick")
async def tick(background_tasks: BackgroundTasks, x_scheduler_secret: str | None = Header(None)):
    _check_secret(x_scheduler_secret)
    supabase = get_supabase()
    now = datetime.now(timezone.utc)
    expired = expire_subscriptions(supabase, now)
    payments = await recheck_paynow(supabase, now)
    runs = await auto_clean(supabase, now)
    if runs:
        background_tasks.add_task(execute_runs, runs)
    logger.info(f"tick: expired={expired} paynow_checked={payments} auto_runs={len(runs)}")
    return {"expired": expired, "paynow_checked": payments, "auto_runs": len(runs)}
