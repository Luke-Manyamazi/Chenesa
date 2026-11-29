"""
Signed, expiring OAuth `state` values.

Previously the raw user_id was used as `state`, so anyone could start a
consent flow that attached a mailbox to another user's account. The state is
now `<user_id>.<expiry>.<nonce>.<hmac>` signed with the server secret.
"""
import hashlib
import hmac
import secrets
import time

from ..config import get_settings

STATE_TTL_SECONDS = 15 * 60


def _key() -> bytes:
    return hashlib.sha256(("oauth-state:" + get_settings().encryption_key).encode()).digest()


def _sign(payload: str) -> str:
    return hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def make_state(user_id: str, now: float | None = None) -> str:
    exp = int((now or time.time()) + STATE_TTL_SECONDS)
    payload = f"{user_id}.{exp}.{secrets.token_hex(6)}"
    return f"{payload}.{_sign(payload)}"


def read_state(state: str, now: float | None = None) -> str | None:
    """Return the user_id if the state is authentic and unexpired, else None."""
    try:
        user_id, exp, nonce, sig = state.split(".")
    except (ValueError, AttributeError):
        return None
    payload = f"{user_id}.{exp}.{nonce}"
    if not hmac.compare_digest(sig, _sign(payload)):
        return None
    if int(exp) < (now or time.time()):
        return None
    return user_id
