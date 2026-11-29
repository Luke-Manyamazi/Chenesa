"""
Cleaning service — runs the cleanup pipeline for one mailbox of any type.

Pipeline (rules-first):
  1. Keep rules (user keywords — protected, skip everything else)
  2. OLD_READ pre-classification (age + read status, no AI)
  3. Rules engine (headers, sender domains, subject patterns, no AI)
  4. AI Smart Cleanup (paid plans + smart mode only)
  5. Execute: archive (safe mode) or move to Trash (aggressive / smart)
  6. Log every action to deleted_emails (history + undo)

Nothing is ever permanently deleted.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from loguru import logger
from src.classifier.rules_classifier import RulesClassifier
from src.cleaner.email_cleaner import EmailCleaner
from src.utils.models import ClassificationResult, Email, EmailCategory
from src.utils.rate_limiter import RateLimiter

from ..config import get_settings
from ..db.supabase import get_supabase
from ..plans import get_entitlements
from .mailbox import Mailbox, build_mailbox

VALID_CLEANUP_MODES = {"safe", "aggressive", "smart"}
_BATCH_INSERT_SIZE = 500


@dataclass
class Plan:
    """What the pipeline decided to do with each email."""
    trash: list[tuple[Email, ClassificationResult]] = field(default_factory=list)
    archive: list[tuple[Email, ClassificationResult]] = field(default_factory=list)
    kept: int = 0


def decide(
    emails: list[Email],
    keep_rules: list[tuple[str, str]],
    old_read_days: int,
    mode: str,
    allow_ai: bool,
    ai_classifier=None,
    now: Optional[datetime] = None,
) -> Plan:
    """Pure decision step — no network, easy to test."""
    now = now or datetime.utcnow()
    by_id = {e.id: e for e in emails}
    remaining = emails[:]
    forced_kept = 0
    if keep_rules:
        remaining, protected = EmailCleaner._apply_keep_rules(remaining, keep_rules)
        forced_kept = len(protected)

    results: list[ClassificationResult] = []
    rest: list[Email] = []
    for e in remaining:
        age = (now - e.date.replace(tzinfo=None)).days if e.date else 0
        if e.is_read and age >= old_read_days and not EmailCleaner._is_payslip(e):
            results.append(ClassificationResult(
                e.id, EmailCategory.OLD_READ, "high",
                f"Read email {age} days old (threshold: {old_read_days} days)", "pending_delete",
            ))
        else:
            rest.append(e)

    rule_results, unmatched = RulesClassifier().classify_batch(rest, old_read_threshold_days=old_read_days)
    results.extend(rule_results)

    if allow_ai and mode == "smart" and unmatched and ai_classifier is not None:
        for i in range(0, len(unmatched), 20):
            results.extend(ai_classifier.classify_batch(unmatched[i : i + 20], old_read_days))
    else:
        results.extend(
            ClassificationResult(e.id, EmailCategory.KEEP, "medium",
                                 "No rule matched — kept for safety", "kept")
            for e in unmatched
        )

    plan = Plan(kept=forced_kept)
    for r in results:
        e = by_id.get(r.email_id)
        if e is None:
            continue
        if mode == "safe":
            # Archive newsletters + social; trash confirmed spam; leave OLD_READ alone
            if r.category in (EmailCategory.MARKETING, EmailCategory.SOCIAL):
                plan.archive.append((e, r))
            elif r.category == EmailCategory.SPAM:
                plan.trash.append((e, r))
            else:
                plan.kept += 1
        else:
            if r.action_taken == "pending_delete":
                plan.trash.append((e, r))
            else:
                plan.kept += 1
    return plan


def execute(mailbox: Mailbox, plan: Plan) -> tuple[list[dict], int]:
    """Apply the plan. Returns (log_records, errors)."""
    records: list[dict] = []
    errors = 0
    for action, items, fn in (("archived", plan.archive, mailbox.archive),
                              ("trashed", plan.trash, mailbox.trash)):
        if not items:
            continue
        result_by_id = {e.id: r for e, r in items}
        done, errs = fn([e for e, _ in items])
        errors += errs
        for e in done:
            records.append({"email": e, "result": result_by_id[e.id], "action": action})
    return records, errors


async def run_for_account(
    user_id: str,
    account_id: str,
    run_id: str,
    cleanup_mode: str = "aggressive",
    mailbox: Optional[Mailbox] = None,
) -> dict:
    supabase = get_supabase()
    settings = get_settings()
    if cleanup_mode not in VALID_CLEANUP_MODES:
        cleanup_mode = "aggressive"

    try:
        acc = (
            supabase.table("email_accounts").select("*")
            .eq("id", account_id).eq("user_id", user_id).single().execute()
        ).data
        if not acc:
            raise ValueError("Mailbox not found")

        ent = get_entitlements(supabase, user_id)
        budget = min(ent.plan.per_run_cap, ent.emails_remaining)
        if budget <= 0:
            raise ValueError("Monthly email allowance used up. Upgrade or wait for next month.")
        allow_ai = ent.plan.allow_ai
        if cleanup_mode == "smart" and not allow_ai:
            cleanup_mode = "aggressive"

        profile = (
            supabase.table("profiles").select("old_read_days").eq("id", user_id).single().execute()
        ).data or {}
        old_read_days = profile.get("old_read_days") or 180
        keep_rules = [
            (r["keyword"], r["match_field"])
            for r in (supabase.table("keep_rules").select("keyword, match_field")
                      .eq("user_id", user_id).execute().data or [])
        ]

        mb = mailbox or build_mailbox(acc, supabase)
        ai = None
        if allow_ai and cleanup_mode == "smart":
            from src.classifier.claude_classifier import ClaudeClassifier
            ai = ClaudeClassifier(api_key=settings.anthropic_api_key,
                                  rate_limiter=RateLimiter(gmail_rps=5, anthropic_rpm=50))

        def _sync() -> dict:
            mb.connect()
            try:
                emails = mb.fetch(budget)
                plan = decide(emails, keep_rules, old_read_days, cleanup_mode, allow_ai, ai)
                records, errors = execute(mb, plan)
            finally:
                mb.close()
            return {"fetched": len(emails), "records": records, "kept": plan.kept, "errors": errors}

        stats = await asyncio.to_thread(_sync)

        supabase.table("cleaning_runs").update({
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "emails_fetched": stats["fetched"],
            "emails_deleted": len(stats["records"]),
            "emails_kept": stats["kept"],
            "status": "completed",
        }).eq("id", run_id).execute()
        supabase.table("email_accounts").update({"last_error": None}).eq("id", account_id).execute()

        rows = [{
            "run_id": run_id,
            "user_id": user_id,
            "account_id": account_id,
            "email_id": mb.ref(rec["email"]),
            "subject": rec["email"].subject,
            "sender": rec["email"].sender,
            "category": rec["result"].category.value,
            "confidence": rec["result"].confidence,
            "reasoning": rec["result"].reasoning,
            "action": rec["action"],
        } for rec in stats["records"]]
        for i in range(0, len(rows), _BATCH_INSERT_SIZE):
            supabase.table("deleted_emails").insert(rows[i : i + _BATCH_INSERT_SIZE]).execute()

        logger.info(f"Run {run_id}: fetched={stats['fetched']} actioned={len(rows)} kept={stats['kept']}")
        return {"fetched": stats["fetched"], "actioned": len(rows), "kept": stats["kept"]}

    except Exception as exc:
        logger.error(f"Run {run_id} failed: {exc}")
        supabase.table("cleaning_runs").update({
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "status": "failed",
            "error_message": str(exc)[:500],
        }).eq("id", run_id).execute()
        supabase.table("email_accounts").update({"last_error": str(exc)[:300]}).eq("id", account_id).execute()
        return {"error": str(exc)}
