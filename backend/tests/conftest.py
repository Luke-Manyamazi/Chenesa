import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.update({
    "SUPABASE_URL": "https://example.supabase.co",
    "SUPABASE_SERVICE_ROLE_KEY": "service-role",
    "SUPABASE_JWT_SECRET": "jwt-secret",
    "ANTHROPIC_API_KEY": "sk-test",
    "ENCRYPTION_KEY": "2Hq7Yb1xq0xz1R2cN0k8b5pX6Jt3m4n5o6p7q8r9s0A=",
    "SCHEDULER_SECRET": "tick-secret",
    "FRONTEND_URL": "https://app.chenesa.test",
    "BACKEND_URL": "https://api.chenesa.test",
    "MICROSOFT_CLIENT_ID": "ms-client",
    "MICROSOFT_CLIENT_SECRET": "ms-secret",
    "MICROSOFT_REDIRECT_URI": "https://api.chenesa.test/auth/microsoft/callback",
    "PAYFAST_MERCHANT_ID": "10000100",
    "PAYFAST_MERCHANT_KEY": "46f0cd694581a",
    "PAYFAST_PASSPHRASE": "jt7NOE43FZPn",
    "PAYFAST_SANDBOX": "true",
    "PAYNOW_INTEGRATION_ID": "1201",
    "PAYNOW_INTEGRATION_KEY": "3e9fed89-60e1-4ce5-ab6e-6b1eb2d4f977",
    "PAYNOW_AUTH_EMAIL": "merchant@chenesa.test",
})

from fastapi.testclient import TestClient  # noqa: E402

from tests.fake_supabase import FakeSupabase  # noqa: E402

USER = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def db(monkeypatch):
    from app.config import get_settings
    get_settings.cache_clear()
    fake = FakeSupabase()
    import app.main  # noqa: F401  (load every module first)
    for name, mod in list(sys.modules.items()):
        if (name.startswith("app.") or name == "app") and hasattr(mod, "get_supabase"):
            monkeypatch.setattr(mod, "get_supabase", lambda: fake)
    fake.add("profiles", id=USER, email="luke@example.com")
    fake.add("profiles", id=OTHER, email="tari@example.com")
    return fake


@pytest.fixture
def client(db):
    from app.main import app
    from app.dependencies import get_current_user
    state = {"user": USER}
    app.dependency_overrides[get_current_user] = lambda: state["user"]
    c = TestClient(app)
    c.as_user = lambda uid: state.__setitem__("user", uid)
    yield c
    app.dependency_overrides.clear()
