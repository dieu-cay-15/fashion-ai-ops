from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Fashion AI-Ops v3 (Omnichannel Scale)"
    demo_mode: bool = True
    database_url: str = f"sqlite+aiosqlite:///{(BASE_DIR / 'fashion_ai_ops.db').as_posix()}"
    redis_url: str = ""  # Docker Compose: redis://redis:6379/0

    # JWT Authentication & RBAC
    jwt_secret: str = "fashion-ai-ops-v3-change-me-in-production"
    jwt_expire_hours: int = 24

    # OpenAI API (gpt-4o-mini for Chat + Tool Calling + Vision) + Daily Token Cost Guardrail
    llm_provider: str = "openai"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    daily_openai_budget_usd: float = 5.0
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # Facebook Graph API (fallback default; v3 supports per-page tokens in `sales_channels`)
    fb_verify_token: str = "fashion_ai_ops_verify_2026"
    fb_page_access_token: str = ""
    fb_app_secret: str = ""

    # Zalo OA / Shopee / TikTok defaults (per-channel credentials stored in `sales_channels`)
    zalo_oa_secret: str = ""
    shopee_partner_id: str = ""
    shopee_partner_key: str = ""
    tiktok_app_key: str = ""
    tiktok_app_secret: str = ""

    # Telegram Alert Hub
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # GHTK API
    ghtk_base_url: str = "https://services-staging.ghtklab.com"
    ghtk_api_token: str = ""
    ghtk_partner_code: str = ""
    shop_pick_name: str = "Kho Fashion AI-Ops Ha Noi"
    shop_pick_address: str = "So 26 Ngo 193 Phu Dien"
    shop_pick_province: str = "Ha Noi"
    shop_pick_district: str = "Bac Tu Liem"
    shop_pick_ward: str = "Phu Dien"
    shop_pick_tel: str = "0900000001"

    data_dir: Path = BASE_DIR / "data"


settings = Settings()
