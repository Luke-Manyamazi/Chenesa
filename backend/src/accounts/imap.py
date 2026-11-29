"""
Universal IMAP account — Yahoo, iCloud, AOL, Zoho, GMX, Fastmail, Gmail (app
password), cPanel/custom domains and any IMAP-over-SSL server.

Safety model (matches Gmail): nothing is ever permanently deleted.
  - "trash"   → messages are MOVED to the server's Trash folder
  - "archive" → messages are MOVED to the Archive folder (created if missing)
  - "undo"    → messages are found again by their Message-ID header and moved
                back to INBOX

Microsoft mailboxes (Outlook.com, Hotmail, Live, Microsoft 365) no longer
accept passwords over IMAP; those use the Microsoft Graph provider instead.

Performance: headers for all messages are fetched in ONE UID FETCH command,
and moves are done in chunks of 500 UIDs.
"""
from __future__ import annotations

import email as email_lib
import imaplib
import re
import ssl
from datetime import datetime
from email.header import decode_header
from typing import Optional

from loguru import logger

from src.accounts.base import BaseEmailAccount
from src.utils.models import Email
from src.utils.rate_limiter import RateLimiter

# ---------------------------------------------------------------------------
# Known provider IMAP settings (auto-detected from email domain)
# ---------------------------------------------------------------------------

PROVIDER_SETTINGS: dict[str, dict] = {
    "gmail.com":        {"host": "imap.gmail.com",       "port": 993},
    "googlemail.com":   {"host": "imap.gmail.com",       "port": 993},
    "yahoo.com":        {"host": "imap.mail.yahoo.com",  "port": 993},
    "yahoo.co.uk":      {"host": "imap.mail.yahoo.com",  "port": 993},
    "yahoo.co.za":      {"host": "imap.mail.yahoo.com",  "port": 993},
    "ymail.com":        {"host": "imap.mail.yahoo.com",  "port": 993},
    "rocketmail.com":   {"host": "imap.mail.yahoo.com",  "port": 993},
    "icloud.com":       {"host": "imap.mail.me.com",     "port": 993},
    "me.com":           {"host": "imap.mail.me.com",     "port": 993},
    "mac.com":          {"host": "imap.mail.me.com",     "port": 993},
    "aol.com":          {"host": "imap.aol.com",         "port": 993},
    "aim.com":          {"host": "imap.aol.com",         "port": 993},
    "zoho.com":         {"host": "imap.zoho.com",        "port": 993},
    "zohomail.com":     {"host": "imap.zoho.com",        "port": 993},
    "gmx.com":          {"host": "imap.gmx.com",         "port": 993},
    "gmx.net":          {"host": "imap.gmx.net",         "port": 993},
    "web.de":           {"host": "imap.web.de",          "port": 993},
    "fastmail.com":     {"host": "imap.fastmail.com",    "port": 993},
    "fastmail.fm":      {"host": "imap.fastmail.com",    "port": 993},
    "mweb.co.za":       {"host": "imap.mweb.co.za",      "port": 993},
}

# Domains that must use "Sign in with Microsoft" (password IMAP is disabled)
MICROSOFT_CONSUMER_DOMAINS = {
    "outlook.com", "hotmail.com", "live.com", "msn.com", "passport.com",
    "outlook.co.za", "hotmail.co.za", "live.co.za", "hotmail.co.uk", "live.co.uk",
}
MICROSOFT_IMAP_HOSTS = {"outlook.office365.com", "imap-mail.outlook.com", "outlook.office.com"}

# Fallback folder names when the server does not advertise SPECIAL-USE flags
TRASH_FALLBACKS = ["Trash", "[Gmail]/Trash", "[Gmail]/Bin", "Deleted Items",
                   "Deleted Messages", "Deleted", "Bin", "INBOX.Trash"]
ARCHIVE_FALLBACKS = ["Archive", "[Gmail]/All Mail", "Archives", "INBOX.Archive"]

# UID MOVE (RFC 6851) — make sure imaplib accepts the command on every Python
imaplib.Commands.setdefault("MOVE", ("SELECTED",))

_FALLBACK_PORT = 993
_UID_RE = re.compile(rb"UID\s+(\d+)")
_SIZE_RE = re.compile(rb"RFC822\.SIZE\s+(\d+)")
_LIST_RE = re.compile(rb'\((?P<flags>[^)]*)\)\s+(?P<delim>"[^"]*"|NIL)\s+(?P<name>.+)$')

HEADER_FIELDS = (
    "FROM SUBJECT DATE MESSAGE-ID LIST-UNSUBSCRIBE LIST-UNSUBSCRIBE-POST "
    "PRECEDENCE X-MAILER X-CAMPAIGN-ID X-CAMPAIGNID"
)


def detect_imap_settings(email_address: str) -> tuple[str, int]:
    """Auto-detect IMAP host and port from the email domain."""
    domain = email_address.split("@")[-1].lower().strip()
    settings = PROVIDER_SETTINGS.get(domain)
    if settings:
        return settings["host"], settings["port"]
    return "", _FALLBACK_PORT


def is_microsoft_mailbox(email_address: str, imap_host: str = "") -> bool:
    domain = email_address.split("@")[-1].lower().strip()
    return domain in MICROSOFT_CONSUMER_DOMAINS or (imap_host or "").lower() in MICROSOFT_IMAP_HOSTS


def _decode_header_value(value: str) -> str:
    """Decode MIME-encoded email header (handles =?UTF-8?...?= etc.)."""
    if not value:
        return ""
    parts = []
    for chunk, charset in decode_header(value):
        if isinstance(chunk, bytes):
            try:
                parts.append(chunk.decode(charset or "utf-8", errors="replace"))
            except Exception:
                parts.append(chunk.decode("latin-1", errors="replace"))
        else:
            parts.append(str(chunk))
    return " ".join(parts).strip()


def _quote(mailbox: str) -> str:
    """Quote a mailbox name for IMAP commands (names may contain spaces)."""
    if mailbox.startswith('"') and mailbox.endswith('"'):
        return mailbox
    return '"' + mailbox.replace("\\", "\\\\").replace('"', '\\"') + '"'


def parse_list_line(line: bytes) -> Optional[tuple[set[str], str]]:
    """Parse one IMAP LIST response line → ({flags}, mailbox_name)."""
    if not isinstance(line, bytes):
        return None
    m = _LIST_RE.match(line.strip())
    if not m:
        return None
    flags = {f.lower() for f in m.group("flags").decode(errors="replace").split()}
    name = m.group("name").decode(errors="replace").strip()
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return flags, name


class ImapAccount(BaseEmailAccount):
    """Universal IMAP email account with move-to-Trash safety."""

    def __init__(
        self,
        account_name: str,
        email_address: str,
        app_password: str,
        rate_limiter: Optional[RateLimiter] = None,
        imap_host: str = "",
        imap_port: int = 993,
    ) -> None:
        self.account_name = account_name
        self.email_address = email_address
        self._app_password = app_password
        self.rate_limiter = rate_limiter

        if not imap_host:
            detected_host, detected_port = detect_imap_settings(email_address)
            self.imap_host = detected_host
            self.imap_port = detected_port if imap_port == 993 else imap_port
        else:
            self.imap_host = imap_host
            self.imap_port = imap_port

        self._conn: Optional[imaplib.IMAP4] = None
        self._folders: Optional[list[tuple[set[str], str]]] = None
        self._caps: set[str] = set()

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    def _open_connection(self) -> imaplib.IMAP4:
        ssl_context = ssl.create_default_context()
        return imaplib.IMAP4_SSL(host=self.imap_host, port=self.imap_port, ssl_context=ssl_context)

    def authenticate(self) -> None:
        if not self._app_password:
            raise ValueError(f"App password is not set for {self.email_address}.")
        if not self.imap_host:
            raise ValueError(
                f"Cannot auto-detect the IMAP server for {self.email_address}. Please enter it."
            )
        logger.info(f"[{self.account_name}] Connecting to {self.imap_host}:{self.imap_port}…")
        self._conn = self._open_connection()
        try:
            self._conn.login(self.email_address, self._app_password)
        except imaplib.IMAP4.error as exc:
            raise ConnectionError(
                f"Login failed for {self.email_address}. Check the app password "
                f"and that IMAP is enabled. ({exc})"
            ) from exc
        caps: set[str] = {str(c).upper() for c in (getattr(self._conn, "capabilities", ()) or ())}
        try:  # servers often advertise more capabilities after login
            status, data = self._conn.capability()
            if status == "OK" and data and data[0]:
                caps |= {c.upper() for c in data[0].decode(errors="replace").split()}
        except Exception:
            pass
        self._caps = caps
        logger.info(f"[{self.account_name}] IMAP authenticated ✓ ({self.imap_host})")

    def _require(self) -> imaplib.IMAP4:
        if not self._conn:
            raise RuntimeError(f"[{self.account_name}] Call authenticate() first")
        return self._conn

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------

    def fetch_emails(self, max_count: int = 500, folder: str = "INBOX") -> list[Email]:
        conn = self._require()
        conn.select(_quote(folder), readonly=True)

        status, data = conn.uid("search", None, "ALL")
        if status != "OK" or not data or not data[0]:
            return []

        uids = data[0].split()[-max_count:]
        if not uids:
            return []

        emails: list[Email] = []
        for i in range(0, len(uids), 500):
            chunk = b",".join(uids[i : i + 500]).decode()
            status, raw = conn.uid(
                "fetch", chunk,
                f"(UID FLAGS RFC822.SIZE BODY.PEEK[HEADER.FIELDS ({HEADER_FIELDS})])",
            )
            if status != "OK" or not raw:
                continue
            emails.extend(self._parse_fetch(raw))

        emails.sort(key=lambda e: e.date or datetime.min, reverse=True)
        logger.info(f"[{self.account_name}] Fetched {len(emails)} emails")
        return emails

    def _parse_fetch(self, raw: list) -> list[Email]:
        out: list[Email] = []
        for part in raw:
            if not isinstance(part, tuple) or len(part) < 2:
                continue
            info = part[0] if isinstance(part[0], bytes) else b""
            header_bytes = part[1] if isinstance(part[1], bytes) else b""
            uid_match = _UID_RE.search(info)
            if not uid_match:
                continue
            size_match = _SIZE_RE.search(info)
            msg = email_lib.message_from_bytes(header_bytes)
            headers = {k.lower(): _decode_header_value(v) for k, v in msg.items()}
            out.append(Email(
                id=uid_match.group(1).decode(),
                account_name=self.account_name,
                subject=headers.get("subject") or "(no subject)",
                sender=headers.get("from") or "(unknown)",
                date=self._parse_date(msg.get("date", "")),
                is_read=b"\\Seen" in info,
                snippet="",
                labels=[],
                raw_headers=headers,
                size_bytes=int(size_match.group(1)) if size_match else 0,
            ))
        return out

    @staticmethod
    def _parse_date(date_str: str) -> datetime:
        if not date_str:
            return datetime.utcnow()
        try:
            from email.utils import parsedate_to_datetime
            return parsedate_to_datetime(date_str.strip()).replace(tzinfo=None)
        except Exception:
            return datetime.utcnow()

    # ------------------------------------------------------------------
    # Folders
    # ------------------------------------------------------------------

    def list_folders(self) -> list[tuple[set[str], str]]:
        if self._folders is None:
            conn = self._require()
            status, data = conn.list()
            folders = []
            if status == "OK":
                for line in data or []:
                    parsed = parse_list_line(line)
                    if parsed:
                        folders.append(parsed)
            self._folders = folders
        return self._folders

    def special_folder(self, kind: str, create: bool = False) -> Optional[str]:
        """Find the Trash or Archive folder (by SPECIAL-USE flag, then by name)."""
        flag = "\\trash" if kind == "trash" else "\\archive"
        fallbacks = TRASH_FALLBACKS if kind == "trash" else ARCHIVE_FALLBACKS
        folders = self.list_folders()
        for flags, name in folders:
            if flag in flags:
                return name
        by_lower = {name.lower(): name for _, name in folders}
        for candidate in fallbacks:
            if candidate.lower() in by_lower:
                return by_lower[candidate.lower()]
        if create:
            name = "Trash" if kind == "trash" else "Archive"
            status, _ = self._require().create(_quote(name))
            if status == "OK":
                self._folders = None
                return name
        return None

    # ------------------------------------------------------------------
    # Moves (never permanent delete)
    # ------------------------------------------------------------------

    def _move(self, uids: list[str], dest: str) -> tuple[list[str], int]:
        """Move UIDs from the currently selected folder to dest.

        Returns (moved_uids, error_count)."""
        conn = self._require()
        moved: list[str] = []
        errors = 0
        for i in range(0, len(uids), 500):
            chunk = uids[i : i + 500]
            uid_set = ",".join(chunk)
            try:
                if "MOVE" in self._caps:
                    status, _ = conn.uid("move", uid_set, _quote(dest))
                else:
                    status, _ = conn.uid("copy", uid_set, _quote(dest))
                    if status == "OK":
                        conn.uid("store", uid_set, "+FLAGS.SILENT", r"(\Deleted)")
                        if "UIDPLUS" in self._caps:
                            conn.uid("expunge", uid_set)
                        else:
                            conn.expunge()
                if status == "OK":
                    moved.extend(chunk)
                else:
                    errors += len(chunk)
            except Exception as exc:
                logger.error(f"[{self.account_name}] Move to {dest} failed: {exc}")
                errors += len(chunk)
        return moved, errors

    def move_to(self, kind: str, uids: list[str]) -> tuple[list[str], int]:
        if not uids:
            return [], 0
        dest = self.special_folder(kind, create=(kind == "archive"))
        if not dest:
            logger.error(f"[{self.account_name}] No {kind} folder found — nothing moved")
            return [], len(uids)
        self._require().select("INBOX", readonly=False)
        return self._move(uids, dest)

    def batch_trash(self, uids: list[str]) -> tuple[list[str], int]:
        return self.move_to("trash", uids)

    def batch_archive(self, uids: list[str]) -> tuple[list[str], int]:
        return self.move_to("archive", uids)

    def restore_message_ids(self, kind: str, message_ids: list[str]) -> tuple[int, int]:
        """Undo: find messages by Message-ID in Trash/Archive and move to INBOX."""
        if not message_ids:
            return 0, 0
        folder = self.special_folder(kind)
        if not folder:
            return 0, len(message_ids)
        conn = self._require()
        conn.select(_quote(folder), readonly=False)
        found: list[str] = []
        missing = 0
        for mid in message_ids:
            if not mid or not mid.startswith("<"):
                missing += 1
                continue
            status, data = conn.uid("search", None, "HEADER", "Message-ID", _quote(mid))
            hits = (data[0].split() if status == "OK" and data and data[0] else [])
            if hits:
                found.append(hits[-1].decode())
            else:
                missing += 1
        moved, errors = self._move(found, "INBOX")
        return len(moved), errors + missing

    # Back-compat with the BaseEmailAccount interface (CLI path)
    def delete_email(self, email_id: str, dry_run: bool = False) -> bool:
        if dry_run:
            return True
        moved, errors = self.batch_trash([email_id])
        return errors == 0 and len(moved) == 1

    def batch_delete_emails(self, email_ids: list[str]) -> tuple[int, int]:
        moved, errors = self.batch_trash(email_ids)
        return len(moved), errors

    # ------------------------------------------------------------------

    def close(self) -> None:
        if self._conn:
            try:
                self._conn.logout()
            except Exception:
                pass
            self._conn = None

    def __del__(self) -> None:
        self.close()
