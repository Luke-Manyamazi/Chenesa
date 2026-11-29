from functools import lru_cache
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    supabase_url: str
    supabase_service_role_key: str
    supabase_jwt_secret: str
    anthropic_api_key: str
    encryption_key: str

    # Public URLs
    frontend_url: str = "http://localhost:3000"
    backend_url: str = "http://localhost:8000"   # this API's public base URL
    cors_origins: str = ""                        # comma-separated; empty = frontend_url only

    # Shared secret for /internal/* (GitHub Actions scheduler)
    scheduler_secret: str = ""

    # Google (Gmail API)
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""

    # Microsoft (Outlook.com, Hotmail, Microsoft 365 via Graph)
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_redirect_uri: str = ""
    microsoft_tenant: str = "common"

    # PayFast — South Africa (charges in ZAR, recurring monthly)
    payfast_merchant_id:  str  = ""
    payfast_merchant_key: str  = ""
    payfast_passphrase:   str  = ""
    payfast_sandbox:      bool = True
    payfast_pro_zar:      float = 95.0     # ≈ $5
    payfast_business_zar: float = 279.0    # ≈ $15

    # Paynow — Zimbabwe (charges in USD; EcoCash, OneMoney, Visa/Mastercard)
    paynow_integration_id:  str = ""
    paynow_integration_key: str = ""
    paynow_auth_email:      str = ""   # merchant email; required by Paynow test mode

    class Config:
        env_file = ".env"


@lru_cache
def get_settings() -> Settings:
    return Settings()
