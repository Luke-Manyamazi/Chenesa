"""
Single source of truth for Chenesa plans, entitlements and monthly usage.

Pricing is in USD. Limits are a monthly email allowance (emails scanned),
not a number of runs.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional


@dataclass(frozen=True)
class Plan:
    key: str
    name: str
    price_usd_monthly: float
    price_usd_annual: float
    monthly_emails: int
    per_run_cap: int
    max_accounts: int
    allow_ai: bool
    auto_clean: bool
    team_seats: int          # total people incl. owner (1 = no team)


PLANS: dict[str, Plan] = {
    "free": Plan("free", "Free", 0, 0, monthly_emails=1_000, per_run_cap=1_000,
                 max_accounts=1, allow_ai=False, auto_clean=False, team_seats=1),
    "pro": Plan("pro", "Pro", 5, 50, monthly_emails=25_000, per_run_cap=5_000,
                max_accounts=3, allow_ai=True, auto_clean=True, team_seats=1),
    "business": Plan("business", "Business", 15, 150, monthly_emails=100_000, per_run_cap=10_000,
                     max_accounts=20, allow_ai=True, auto_clean=True, team_seats=5),
}

PAID_PLANS = {"pro", "business"}
AUTO_CLEAN_INTERVAL_HOURS = 6
GRACE_DAYS = 3


def _parse_ts(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def own_plan(profile: dict, now: Optional[datetime] = None) -> str:
    """The plan a user pays for, falling back to free once it has expired."""
    now = now or datetime.now(timezone.utc)
    plan = (profile or {}).get("subscription_plan") or "free"
    if plan not in PLANS:
        plan = "free"
    if plan == "free":
        return "free"
    end = _parse_ts(profile.get("subscription_end"))
    if end is not None and end < now:
        return "free"
    return plan


def month_start(now: Optional[datetime] = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


@dataclass
class Entitlements:
    plan: Plan
    source: str               # "own" | "team"
    team_owner_id: Optional[str]
    emails_used: int

    @property
    def emails_remaining(self) -> int:
        return max(0, self.plan.monthly_emails - self.emails_used)

    def as_dict(self) -> dict:
        p = self.plan
        return {
            "plan": p.key,
            "plan_name": p.name,
            "source": self.source,
            "team_owner_id": self.team_owner_id,
            "monthly_emails": p.monthly_emails,
            "emails_used": self.emails_used,
            "emails_remaining": self.emails_remaining,
            "per_run_cap": p.per_run_cap,
            "max_accounts": p.max_accounts,
            "allow_ai": p.allow_ai,
            "auto_clean": p.auto_clean,
            "team_seats": p.team_seats,
            "period_start": month_start().isoformat(),
        }


def emails_used_this_month(supabase, user_id: str) -> int:
    rows = (
        supabase.table("cleaning_runs")
        .select("emails_fetched")
        .eq("user_id", user_id)
        .gte("started_at", month_start().isoformat())
        .execute()
    )
    return sum(int(r.get("emails_fetched") or 0) for r in (rows.data or []))


def get_profile(supabase, user_id: str) -> dict:
    row = supabase.table("profiles").select("*").eq("id", user_id).single().execute()
    return row.data or {}


def get_entitlements(supabase, user_id: str, profile: Optional[dict] = None) -> Entitlements:
    """Own plan, or the team owner's Business plan when that is better."""
    profile = profile if profile is not None else get_profile(supabase, user_id)
    best = own_plan(profile)
    source, owner_id = "own", None

    if best != "business":
        membership = (
            supabase.table("team_members")
            .select("team_id, teams(owner_id)")
            .eq("user_id", user_id)
            .eq("status", "active")
            .execute()
        )
        for m in membership.data or []:
            oid = (m.get("teams") or {}).get("owner_id")
            if not oid or oid == user_id:
                continue
            owner = get_profile(supabase, oid)
            if own_plan(owner) == "business":
                best, source, owner_id = "business", "team", oid
                break

    used = emails_used_this_month(supabase, user_id)
    return Entitlements(PLANS[best], source, owner_id, used)
