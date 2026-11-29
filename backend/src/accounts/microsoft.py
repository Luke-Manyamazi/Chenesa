"""
Microsoft mailbox via Microsoft Graph — Outlook.com, Hotmail, Live and
Microsoft 365 / Office 365 work or school accounts.

Microsoft switched off password (basic) authentication for IMAP, so these
mailboxes are reached with OAuth ("Sign in with Microsoft") and the Graph
mail API instead.

Safety model:
  - "trash"   → move to Deleted Items (well-known folder `deleteditems`)
  - "archive" → move to Archive (well-known folder `archive`)
  - "undo"    → move back to Inbox
Message ids are requested as *immutable* ids (Prefer: IdType="ImmutableId"),
so an id stays the same when the message moves between folders. That is what
makes undo possible.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Callable, Optional

import httpx
from loguru import logger

from src.accounts.base import BaseEmailAccount
from src.utils.models import Email

GRAPH = "https://graph.microsoft.com/v1.0"
TOKEN_URL = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
SCOPES = "offline_access openid email User.Read Mail.ReadWrite"
SIZE_PROP = "Integer 0x0E08"   # PidTagMessageSize
BATCH_SIZE = 20                # Graph JSON batching limit

_SELECT = "id,subject,from,receivedDateTime,isRead,bodyPreview,internetMessageHeaders"
_SELECT_NO_HEADERS = "id,subject,from,receivedDateTime,isRead,bodyPreview"


class MicrosoftAccount(BaseEmailAccount):
    def __init__(
        self,
        account_name: str,
        email_address: str,
        token_data: dict,
        client_id: str,
        client_secret: str,
        tenant: str = "common",
        on_token_refresh: Optional[Callable[[dict], None]] = None,
        http: Optional[httpx.Client] = None,
    ) -> None:
        self.account_name = account_name
        self.email_address = email_address
        self._tokens = dict(token_data)
        self._client_id = client_id
        self._client_secret = client_secret
        self._tenant = tenant or "common"
        self._on_refresh = on_token_refresh
        self._http = http or httpx.Client(timeout=30)

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------

    def authenticate(self) -> None:
        if self._expired():
            self._refresh()

    def _expired(self) -> bool:
        return float(self._tokens.get("expires_at") or 0) < time.time() + 120

    def _refresh(self) -> None:
        refresh_token = self._tokens.get("refresh_token")
        if not refresh_token:
            raise PermissionError("Microsoft sign-in expired. Please reconnect this mailbox.")
        resp = self._http.post(
            TOKEN_URL.format(tenant=self._tenant),
            data={
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "scope": SCOPES,
            },
        )
        if resp.status_code != 200:
            raise PermissionError(
                "Microsoft sign-in expired or was revoked. Please reconnect this mailbox."
            )
        data = resp.json()
        self._tokens.update({
            "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token", refresh_token),  # Microsoft rotates these
            "expires_at": time.time() + int(data.get("expires_in", 3600)),
        })
        if self._on_refresh:
            self._on_refresh(dict(self._tokens))

    def _headers(self) -> dict:
        if self._expired():
            self._refresh()
        return {
            "Authorization": f"Bearer {self._tokens['access_token']}",
            "Prefer": 'IdType="ImmutableId"',
        }

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        for attempt in range(4):
            resp = self._http.request(method, url, headers=self._headers(), **kwargs)
            if resp.status_code == 401 and attempt == 0:
                self._refresh()
                continue
            if resp.status_code in (429, 503, 504):
                wait = float(resp.headers.get("Retry-After", 2 ** attempt))
                time.sleep(min(wait, 30))
                continue
            return resp
        return resp

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------

    def fetch_emails(self, max_count: int = 500) -> list[Email]:
        emails: list[Email] = []
        select = _SELECT
        url: Optional[str] = f"{GRAPH}/me/mailFolders/inbox/messages"
        params: Optional[dict] = {
            "$top": str(min(100, max_count)),
            "$select": select,
            "$orderby": "receivedDateTime desc",
            "$expand": f"singleValueExtendedProperties($filter=id eq '{SIZE_PROP}')",
        }
        while url and len(emails) < max_count:
            resp = self._request("GET", url, params=params)
            if resp.status_code == 400 and select == _SELECT:
                # Some tenants reject header selection in list queries — retry without
                select = _SELECT_NO_HEADERS
                params = dict(params or {}, **{"$select": select})
                continue
            if resp.status_code != 200:
                raise RuntimeError(f"Microsoft Graph error {resp.status_code}: {resp.text[:200]}")
            body = resp.json()
            for m in body.get("value", []):
                emails.append(self._to_email(m))
                if len(emails) >= max_count:
                    break
            url, params = body.get("@odata.nextLink"), None
        logger.info(f"[{self.account_name}] Fetched {len(emails)} emails (Graph)")
        return emails

    def _to_email(self, m: dict) -> Email:
        sender = (m.get("from") or {}).get("emailAddress") or {}
        name, addr = sender.get("name") or "", sender.get("address") or ""
        headers = {
            (h.get("name") or "").lower(): h.get("value") or ""
            for h in (m.get("internetMessageHeaders") or [])
        }
        size = 0
        for prop in m.get("singleValueExtendedProperties") or []:
            if prop.get("id", "").lower() == SIZE_PROP.lower():
                try:
                    size = int(prop.get("value") or 0)
                except ValueError:
                    size = 0
        received = m.get("receivedDateTime") or ""
        try:
            date = datetime.fromisoformat(received.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            date = datetime.utcnow()
        return Email(
            id=m["id"],
            account_name=self.account_name,
            subject=m.get("subject") or "(no subject)",
            sender=f"{name} <{addr}>" if name else addr,
            date=date,
            is_read=bool(m.get("isRead")),
            snippet=(m.get("bodyPreview") or "")[:200],
            labels=[],
            raw_headers=headers,
            size_bytes=size,
        )

    # ------------------------------------------------------------------
    # Moves (batched, 20 per request)
    # ------------------------------------------------------------------

    def move(self, ids: list[str], destination: str) -> tuple[list[str], int]:
        """Move messages; returns (ids_moved, error_count)."""
        moved: list[str] = []
        errors = 0
        for i in range(0, len(ids), BATCH_SIZE):
            chunk = ids[i : i + BATCH_SIZE]
            payload = {
                "requests": [
                    {
                        "id": str(n),
                        "method": "POST",
                        "url": f"/me/messages/{mid}/move",
                        "headers": {"Content-Type": "application/json",
                                    "Prefer": 'IdType="ImmutableId"'},
                        "body": {"destinationId": destination},
                    }
                    for n, mid in enumerate(chunk)
                ]
            }
            resp = self._request("POST", f"{GRAPH}/$batch", json=payload)
            if resp.status_code != 200:
                errors += len(chunk)
                continue
            ok_ids = set()
            for r in resp.json().get("responses", []):
                if 200 <= int(r.get("status", 500)) < 300:
                    try:
                        ok_ids.add(chunk[int(r.get("id"))])
                    except (ValueError, IndexError, TypeError):
                        pass
            moved.extend(m for m in chunk if m in ok_ids)
            errors += len(chunk) - len(ok_ids)
        return moved, errors

    def batch_trash(self, ids: list[str]) -> tuple[list[str], int]:
        return self.move(ids, "deleteditems")

    def batch_archive(self, ids: list[str]) -> tuple[list[str], int]:
        return self.move(ids, "archive")

    def restore(self, ids: list[str]) -> tuple[int, int]:
        moved, errors = self.move(ids, "inbox")
        return len(moved), errors

    def delete_email(self, email_id: str, dry_run: bool = False) -> bool:
        if dry_run:
            return True
        moved, _ = self.batch_trash([email_id])
        return len(moved) == 1

    def close(self) -> None:
        try:
            self._http.close()
        except Exception:
            pass
