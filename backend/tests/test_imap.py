"""IMAP provider: fetch headers, move to Trash/Archive (never delete), undo by Message-ID."""
import imaplib

import pytest

from src.accounts.imap import (
    ImapAccount, detect_imap_settings, is_microsoft_mailbox, parse_list_line,
)


def _msg(mid, subject, sender="Shop <news@shop.com>", extra=""):
    return (
        f"From: {sender}\r\nSubject: {subject}\r\nDate: Mon, 02 Jan 2023 10:00:00 +0000\r\n"
        f"Message-ID: {mid}\r\n{extra}\r\n"
    ).encode()


class FakeIMAP:
    def __init__(self, caps=("IMAP4REV1", "MOVE", "UIDPLUS"), folders=None):
        self.capabilities = ("IMAP4REV1",)
        self._caps = caps
        self.next_uid = 100
        self.folders = folders or {
            "INBOX": {},
            "Deleted Messages": {},
            "Sent": {},
        }
        self.flags = {"Deleted Messages": "\\Trash"}
        self.selected = None
        self.log = []

    def login(self, user, pw):
        if pw != "good":
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return "OK", [b"logged in"]

    def capability(self):
        return "OK", [" ".join(self._caps).encode()]

    def list(self):
        lines = []
        for name in self.folders:
            flag = self.flags.get(name, "")
            lines.append(f'(\\HasNoChildren {flag}) "/" "{name}"'.replace("  ", " ").encode())
        return "OK", lines

    def create(self, name):
        self.folders[name.strip('"')] = {}
        return "OK", [b""]

    def select(self, name, readonly=False):
        self.selected = name.strip('"')
        return "OK", [str(len(self.folders[self.selected])).encode()]

    def add(self, folder, raw, seen=True, size=2048):
        self.next_uid += 1
        self.folders[folder][str(self.next_uid)] = {"raw": raw, "seen": seen, "size": size, "deleted": False}
        return str(self.next_uid)

    def _uids(self, uid_set):
        return [u for u in uid_set.split(",") if u]

    def uid(self, cmd, *args):
        box = self.folders[self.selected]
        self.log.append((cmd, args))
        if cmd == "search":
            if args[1:] == ("ALL",):
                return "OK", [" ".join(sorted(box, key=int)).encode()]
            mid = args[3].strip('"')
            hits = [u for u, m in box.items() if f"Message-ID: {mid}".encode() in m["raw"]]
            return "OK", [" ".join(hits).encode()]
        if cmd == "fetch":
            out = []
            for n, u in enumerate(self._uids(args[0]), 1):
                m = box[u]
                flags = "\\Seen" if m["seen"] else ""
                info = f"{n} (UID {u} FLAGS ({flags}) RFC822.SIZE {m['size']} BODY[HEADER.FIELDS (...)] {{{len(m['raw'])}}}".encode()
                out += [(info, m["raw"]), b")"]
            return "OK", out
        if cmd in ("move", "copy"):
            dest = args[1].strip('"')
            for u in self._uids(args[0]):
                self.add(dest, box[u]["raw"], box[u]["seen"], box[u]["size"])
                if cmd == "move":
                    del box[u]
            return "OK", [b""]
        if cmd == "store":
            for u in self._uids(args[0]):
                box[u]["deleted"] = True
            return "OK", [b""]
        if cmd == "expunge":
            for u in self._uids(args[0]):
                if box.get(u, {}).get("deleted"):
                    del box[u]
            return "OK", [b""]
        raise AssertionError(cmd)

    def expunge(self):
        for u in [u for u, m in self.folders[self.selected].items() if m["deleted"]]:
            del self.folders[self.selected][u]
        return "OK", [b""]

    def logout(self):
        return "BYE", [b""]


def make(fake, pw="good", email="me@yahoo.com"):
    acct = ImapAccount(account_name=email, email_address=email, app_password=pw)
    acct._open_connection = lambda: fake
    return acct


def test_detects_hosts_and_microsoft_domains():
    assert detect_imap_settings("a@yahoo.com") == ("imap.mail.yahoo.com", 993)
    assert detect_imap_settings("a@icloud.com")[0] == "imap.mail.me.com"
    assert detect_imap_settings("a@company.co.za") == ("", 993)
    assert is_microsoft_mailbox("a@hotmail.com")
    assert is_microsoft_mailbox("a@company.co.za", "outlook.office365.com")
    assert not is_microsoft_mailbox("a@yahoo.com", "imap.mail.yahoo.com")


def test_parse_list_line():
    assert parse_list_line(b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Trash"') == ({"\\hasnochildren", "\\trash"}, "[Gmail]/Trash")
    assert parse_list_line(b'(\\HasNoChildren) "." INBOX.Archive')[1] == "INBOX.Archive"


def test_bad_password_raises_clear_error():
    acct = make(FakeIMAP(), pw="bad")
    with pytest.raises(ConnectionError, match="Check the app password"):
        acct.authenticate()


def test_fetch_reads_headers_flags_and_size():
    fake = FakeIMAP()
    fake.add("INBOX", _msg("<a@x>", "Big sale", extra="List-Unsubscribe: <mailto:u@x>\r\n"), seen=False, size=5000)
    fake.add("INBOX", _msg("<b@x>", "Hello"))
    acct = make(fake)
    acct.authenticate()
    emails = acct.fetch_emails(10)
    by_subject = {e.subject: e for e in emails}
    assert by_subject["Big sale"].raw_headers["list-unsubscribe"] == "<mailto:u@x>"
    assert by_subject["Big sale"].is_read is False
    assert by_subject["Big sale"].size_bytes == 5000
    assert by_subject["Hello"].raw_headers["message-id"] == "<b@x>"
    assert "MOVE" in acct._caps  # read from CAPABILITY after login


def test_trash_moves_to_special_use_folder_and_undo_restores():
    fake = FakeIMAP()
    u1 = fake.add("INBOX", _msg("<a@x>", "Promo"))
    fake.add("INBOX", _msg("<b@x>", "Keep me"))
    acct = make(fake)
    acct.authenticate()
    moved, errors = acct.batch_trash([u1])
    assert moved == [u1] and errors == 0
    assert len(fake.folders["INBOX"]) == 1
    assert len(fake.folders["Deleted Messages"]) == 1   # found via \Trash flag, not deleted

    restored, errors = acct.restore_message_ids("trash", ["<a@x>"])
    assert (restored, errors) == (1, 0)
    assert len(fake.folders["INBOX"]) == 2
    assert fake.folders["Deleted Messages"] == {}


def test_without_move_capability_uses_copy_then_uid_expunge():
    fake = FakeIMAP(caps=("IMAP4REV1", "UIDPLUS"), folders={"INBOX": {}, "Trash": {}})
    fake.flags = {}
    u1 = fake.add("INBOX", _msg("<a@x>", "Promo"))
    acct = make(fake)
    acct.authenticate()
    moved, _ = acct.batch_trash([u1])
    assert moved == [u1]
    assert fake.folders["INBOX"] == {} and len(fake.folders["Trash"]) == 1
    cmds = [c for c, _ in fake.log]
    assert "copy" in cmds and "expunge" in cmds and "move" not in cmds


def test_archive_creates_folder_when_missing():
    fake = FakeIMAP()
    u1 = fake.add("INBOX", _msg("<n@x>", "Newsletter"))
    acct = make(fake)
    acct.authenticate()
    moved, _ = acct.batch_archive([u1])
    assert moved == [u1]
    assert len(fake.folders["Archive"]) == 1
    assert acct.restore_message_ids("archive", ["<n@x>"]) == (1, 0)


def test_no_trash_folder_means_nothing_is_touched():
    fake = FakeIMAP(folders={"INBOX": {}})
    fake.flags = {}
    u1 = fake.add("INBOX", _msg("<a@x>", "Promo"))
    acct = make(fake)
    acct.authenticate()
    moved, errors = acct.batch_trash([u1])
    assert moved == [] and errors == 1
    assert u1 in fake.folders["INBOX"]
