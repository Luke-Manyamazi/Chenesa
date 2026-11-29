"""
One interface over every mailbox type Chenesa supports.

    gmail      → Gmail API (OAuth)
    microsoft  → Microsoft Graph (OAuth) — Outlook.com, Hotmail, Microsoft 365
    imap       → any IMAP server with an app password — Yahoo, iCloud, AOL,
                 Zoho, Gmail (app password), cPanel / company mail servers

Every adapter offers the same operations so the cleaning pipeline, undo and
storage analysis do not care which provider they are talking to:

    connect(), fetch(n), ref(email), trash(emails), archive(emails),
    restore(refs, action), close()

`ref(email)` is the stable reference stored in deleted_emails.email_id so a
run can be undone later.
"""
from __future__ import annotations

import json
from typing import Callable, Optional

from src.utils.models import Email
from src.utils.rate_limiter import RateLimiter

from ..config import get_settings
from .encryption import decrypt, encrypt


class Mailbox:
    email: str
    kind: str

    def connect(self) -> None: ...
    def fetch(self, max_count: int) -> list[Email]: ...
    def ref(self, email: Email) -> str: return email.id
    def trash(self, emails: list[Email]) -> tuple[list[Email], int]: ...
    def archive(self, emails: list[Email]) -> tuple[list[Email], int]: ...
    def restore(self, refs: list[str], action: str) -> tuple[int, int]: ...
    def close(self) -> None: ...


# ── Gmail ─────────────────────────────────────────────────────────────────────

class GmailMailbox(Mailbox):
    kind = "gmail"

    def __init__(self, email: str, token_data: dict, rps: float = 5):
        from src.accounts.gmail import GmailAccount
        self.email = email
        self._token = token_data
        self._acct = GmailAccount(
            account_name=email, email_address=email, token_file="", credentials_file="",
            rate_limiter=RateLimiter(gmail_rps=rps, anthropic_rpm=50),
        )

    def connect(self) -> None:
        import google.oauth2.credentials
        from googleapiclient.discovery import build
        t = self._token
        creds = google.oauth2.credentials.Credentials(
            token=t["token"],
            refresh_token=t.get("refresh_token"),
            token_uri=t.get("token_uri", "https://oauth2.googleapis.com/token"),
            client_id=t.get("client_id"),
            client_secret=t.get("client_secret"),
        )
        self._acct._service = build("gmail", "v1", credentials=creds, cache_discovery=False)

    def fetch(self, max_count: int) -> list[Email]:
        return self._acct.fetch_emails(max_count=max_count)

    def _each(self, emails: list[Email], fn: Callable[[str], bool]) -> tuple[list[Email], int]:
        ok, errors = [], 0
        for e in emails:
            if fn(e.id):
                ok.append(e)
            else:
                errors += 1
        return ok, errors

    def trash(self, emails):
        return self._each(emails, self._acct.delete_email)

    def archive(self, emails):
        return self._each(emails, self._acct.archive_email)

    def restore(self, refs, action):
        fn = self._acct.untrash_email if action == "trashed" else self._acct.restore_to_inbox
        restored = sum(1 for r in refs if fn(r))
        return restored, len(refs) - restored

    def close(self) -> None:
        self._acct.close()


# ── IMAP ──────────────────────────────────────────────────────────────────────

class ImapMailbox(Mailbox):
    kind = "imap"

    def __init__(self, email: str, password: str, host: str, port: int, account=None):
        from src.accounts.imap import ImapAccount
        self.email = email
        self._acct = account or ImapAccount(
            account_name=email, email_address=email, app_password=password,
            imap_host=host, imap_port=port or 993,
        )

    def connect(self) -> None:
        self._acct.authenticate()

    def fetch(self, max_count):
        return self._acct.fetch_emails(max_count=max_count)

    def ref(self, email: Email) -> str:
        # Message-ID survives moves between folders; UIDs do not.
        return (email.raw_headers or {}).get("message-id") or f"uid:{email.id}"

    def _batch(self, emails, fn):
        by_uid = {e.id: e for e in emails}
        moved_uids, errors = fn(list(by_uid))
        return [by_uid[u] for u in moved_uids if u in by_uid], errors

    def trash(self, emails):
        return self._batch(emails, self._acct.batch_trash)

    def archive(self, emails):
        return self._batch(emails, self._acct.batch_archive)

    def restore(self, refs, action):
        kind = "trash" if action == "trashed" else "archive"
        return self._acct.restore_message_ids(kind, refs)

    def close(self) -> None:
        self._acct.close()


# ── Microsoft ─────────────────────────────────────────────────────────────────

class MicrosoftMailbox(Mailbox):
    kind = "microsoft"

    def __init__(self, email: str, token_data: dict,
                 on_refresh: Optional[Callable[[dict], None]] = None, http=None):
        from src.accounts.microsoft import MicrosoftAccount
        s = get_settings()
        self.email = email
        self._acct = MicrosoftAccount(
            account_name=email, email_address=email, token_data=token_data,
            client_id=s.microsoft_client_id, client_secret=s.microsoft_client_secret,
            tenant=s.microsoft_tenant, on_token_refresh=on_refresh, http=http,
        )

    def connect(self) -> None:
        self._acct.authenticate()

    def fetch(self, max_count):
        return self._acct.fetch_emails(max_count=max_count)

    def _batch(self, emails, fn):
        by_id = {e.id: e for e in emails}
        moved, errors = fn(list(by_id))
        return [by_id[m] for m in moved if m in by_id], errors

    def trash(self, emails):
        return self._batch(emails, self._acct.batch_trash)

    def archive(self, emails):
        return self._batch(emails, self._acct.batch_archive)

    def restore(self, refs, action):
        return self._acct.restore(refs)

    def close(self) -> None:
        self._acct.close()


# ── Factory ───────────────────────────────────────────────────────────────────

def build_mailbox(acc: dict, supabase=None) -> Mailbox:
    """Create the right adapter for an email_accounts row."""
    kind = acc.get("type")
    secret = decrypt(acc["encrypted_token"])

    if kind == "gmail":
        return GmailMailbox(acc["email"], json.loads(secret))

    if kind == "microsoft":
        def _save(tokens: dict) -> None:
            if supabase is not None:
                supabase.table("email_accounts").update(
                    {"encrypted_token": encrypt(json.dumps(tokens))}
                ).eq("id", acc["id"]).execute()
        return MicrosoftMailbox(acc["email"], json.loads(secret), on_refresh=_save)

    if kind == "imap":
        return ImapMailbox(acc["email"], secret, acc.get("imap_host") or "", acc.get("imap_port") or 993)

    raise ValueError(f"Unsupported mailbox type: {kind}")
