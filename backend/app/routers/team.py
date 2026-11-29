"""
Teams — on the Business plan the owner can add up to 4 colleagues.
Members get Business features on their own mailboxes; the owner sees each
member's usage. Members never see each other's or the owner's email.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import BaseModel, Field

from ..config import get_settings
from ..db.supabase import get_supabase
from ..dependencies import get_current_user
from ..plans import PLANS, emails_used_this_month, get_profile, own_plan

router = APIRouter()


class InviteIn(BaseModel):
    email: str = Field(..., min_length=5, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class TeamNameIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)


def _my_team(supabase, user_id: str) -> dict | None:
    rows = supabase.table("teams").select("*").eq("owner_id", user_id).execute().data
    return rows[0] if rows else None


@router.get("")
async def get_team(user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    profile = get_profile(supabase, user_id)
    my_email = (profile.get("email") or "").lower()
    plan = own_plan(profile)

    team = _my_team(supabase, user_id)
    owner_view = None
    if team:
        members = supabase.table("team_members").select("*").eq("team_id", team["id"]) \
            .order("invited_at").execute().data or []
        for m in members:
            m["emails_used_this_month"] = emails_used_this_month(supabase, m["user_id"]) if m.get("user_id") else 0
            m["mailboxes"] = len(
                supabase.table("email_accounts").select("id").eq("user_id", m["user_id"]).execute().data or []
            ) if m.get("user_id") else 0
        owner_view = {"team": team, "members": members}

    membership = None
    rows = supabase.table("team_members").select("id, team_id, status, teams(name, owner_id)") \
        .eq("user_id", user_id).eq("status", "active").execute().data or []
    if rows:
        owner = get_profile(supabase, rows[0]["teams"]["owner_id"])
        membership = {"id": rows[0]["id"], "team_name": rows[0]["teams"]["name"],
                      "owner_email": owner.get("email"),
                      "active": own_plan(owner) == "business"}

    invites = []
    if my_email and not membership:
        pending = supabase.table("team_members").select("id, team_id, teams(name, owner_id)") \
            .eq("status", "invited").ilike("email", my_email).execute().data or []
        for inv in pending:
            owner = get_profile(supabase, inv["teams"]["owner_id"])
            invites.append({"id": inv["id"], "team_name": inv["teams"]["name"], "owner_email": owner.get("email")})

    return {
        "can_manage": plan == "business",
        "seats": PLANS["business"].team_seats,
        "owner": owner_view,
        "membership": membership,
        "invites": invites,
    }


@router.post("/invite")
async def invite(body: InviteIn, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    profile = get_profile(supabase, user_id)
    if own_plan(profile) != "business":
        raise HTTPException(403, "Teams are part of the Business plan.")
    email = body.email.strip().lower()
    if email == (profile.get("email") or "").lower():
        raise HTTPException(400, "You're already the team owner.")

    team = _my_team(supabase, user_id) or supabase.table("teams").insert(
        {"owner_id": user_id, "name": "My team"}).execute().data[0]
    members = supabase.table("team_members").select("id, email").eq("team_id", team["id"]).execute().data or []
    if any(m["email"].lower() == email for m in members):
        raise HTTPException(409, "That person is already invited.")
    if len(members) + 1 >= PLANS["business"].team_seats:
        raise HTTPException(403, f"Your plan includes {PLANS['business'].team_seats} people including you.")

    row = supabase.table("team_members").insert({"team_id": team["id"], "email": email}).execute().data[0]

    # Send a sign-up link if they don't have an account yet (Supabase sends the email)
    try:
        supabase.auth.admin.invite_user_by_email(
            email, {"redirect_to": f"{get_settings().frontend_url}/team"})
    except Exception as exc:  # already registered → they'll see the invite when they log in
        logger.info(f"Invite email not sent to {email}: {exc}")
    return row


@router.post("/accept/{member_id}")
async def accept(member_id: str, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    email = (get_profile(supabase, user_id).get("email") or "").lower()
    rows = supabase.table("team_members").select("*").eq("id", member_id).execute().data
    if not rows or rows[0]["email"].lower() != email or rows[0]["status"] != "invited":
        raise HTTPException(404, "Invitation not found")
    if supabase.table("team_members").select("id").eq("user_id", user_id).execute().data:
        raise HTTPException(409, "You're already in a team. Leave it first.")
    supabase.table("team_members").update({
        "user_id": user_id, "status": "active", "joined_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", member_id).execute()
    return {"ok": True}


@router.delete("/members/{member_id}")
async def remove_member(member_id: str, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    team = _my_team(supabase, user_id)
    if not team:
        raise HTTPException(404, "You don't own a team")
    supabase.table("team_members").delete().eq("id", member_id).eq("team_id", team["id"]).execute()
    return {"ok": True}


@router.post("/leave")
async def leave(user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    supabase.table("team_members").delete().eq("user_id", user_id).execute()
    return {"ok": True}


@router.patch("")
async def rename(body: TeamNameIn, user_id: str = Depends(get_current_user)):
    supabase = get_supabase()
    team = _my_team(supabase, user_id)
    if not team:
        raise HTTPException(404, "You don't own a team")
    supabase.table("teams").update({"name": body.name.strip()}).eq("id", team["id"]).execute()
    return {"ok": True}
