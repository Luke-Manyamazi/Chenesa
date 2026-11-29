"""Microsoft Graph provider (Outlook.com / Hotmail / Microsoft 365)."""
import json
import time

import httpx

from src.accounts.microsoft import MicrosoftAccount


def graph_message(i, headers=True):
    m = {
        "id": f"imm-{i}",
        "subject": f"Deal {i}",
        "from": {"emailAddress": {"name": "Shop", "address": "news@shop.com"}},
        "receivedDateTime": "2024-01-02T10:00:00Z",
        "isRead": True,
        "bodyPreview": "Save 50%",
        "singleValueExtendedProperties": [{"id": "Integer 0x0e08", "value": "4096"}],
    }
    if headers:
        m["internetMessageHeaders"] = [{"name": "List-Unsubscribe", "value": "<mailto:x@shop.com>"}]
    return m


def make(handler, tokens=None, saved=None):
    transport = httpx.MockTransport(handler)
    return MicrosoftAccount(
        account_name="me@contoso.com", email_address="me@contoso.com",
        token_data=tokens or {"access_token": "AT", "refresh_token": "RT", "expires_at": time.time() + 3600},
        client_id="cid", client_secret="secret",
        on_token_refresh=(saved.append if saved is not None else None),
        http=httpx.Client(transport=transport),
    )


def test_fetch_paginates_and_maps_fields():
    calls = []

    def handler(req: httpx.Request):
        calls.append(req)
        assert req.headers["Prefer"] == 'IdType="ImmutableId"'
        if "skip" in str(req.url):
            return httpx.Response(200, json={"value": [graph_message(3)]})
        return httpx.Response(200, json={
            "value": [graph_message(1), graph_message(2)],
            "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages?skip=2",
        })

    acct = make(handler)
    emails = acct.fetch_emails(10)
    assert [e.id for e in emails] == ["imm-1", "imm-2", "imm-3"]
    e = emails[0]
    assert e.sender == "Shop <news@shop.com>"
    assert e.raw_headers["list-unsubscribe"] == "<mailto:x@shop.com>"
    assert e.size_bytes == 4096 and e.is_read
    assert len(calls) == 2


def test_fetch_falls_back_when_headers_not_allowed():
    def handler(req):
        if "internetMessageHeaders" in str(req.url):
            return httpx.Response(400, json={"error": {"code": "BadRequest"}})
        return httpx.Response(200, json={"value": [graph_message(1, headers=False)]})

    emails = make(handler).fetch_emails(5)
    assert len(emails) == 1 and emails[0].raw_headers == {}


def test_expired_token_is_refreshed_and_saved():
    saved = []

    def handler(req):
        if "oauth2/v2.0/token" in str(req.url):
            body = dict(x.split("=") for x in req.content.decode().split("&"))
            assert body["grant_type"] == "refresh_token" and body["refresh_token"] == "RT"
            return httpx.Response(200, json={"access_token": "AT2", "refresh_token": "RT2", "expires_in": 3600})
        assert req.headers["Authorization"] == "Bearer AT2"
        return httpx.Response(200, json={"value": []})

    acct = make(handler, tokens={"access_token": "old", "refresh_token": "RT", "expires_at": 0}, saved=saved)
    acct.authenticate()
    acct.fetch_emails(5)
    assert saved and saved[-1]["refresh_token"] == "RT2"   # rotated token persisted


def test_revoked_refresh_token_asks_to_reconnect():
    def handler(req):
        return httpx.Response(400, json={"error": "invalid_grant"})

    acct = make(handler, tokens={"access_token": "x", "refresh_token": "RT", "expires_at": 0})
    try:
        acct.authenticate()
        raise AssertionError("should have raised")
    except PermissionError as exc:
        assert "reconnect" in str(exc)


def test_move_uses_batches_of_20_and_reports_failures():
    batches = []

    def handler(req):
        payload = json.loads(req.content)
        batches.append(payload)
        assert all(r["body"]["destinationId"] == "deleteditems" for r in payload["requests"])
        return httpx.Response(200, json={"responses": [
            {"id": r["id"], "status": 404 if r["url"].endswith("imm-7/move") else 201}
            for r in payload["requests"]
        ]})

    ids = [f"imm-{i}" for i in range(45)]
    moved, errors = make(handler).batch_trash(ids)
    assert [len(b["requests"]) for b in batches] == [20, 20, 5]
    assert errors == 1 and "imm-7" not in moved and len(moved) == 44


def test_restore_moves_back_to_inbox():
    def handler(req):
        payload = json.loads(req.content)
        assert payload["requests"][0]["body"]["destinationId"] == "inbox"
        return httpx.Response(200, json={"responses": [{"id": "0", "status": 201}]})

    assert make(handler).restore(["imm-1"]) == (1, 0)
