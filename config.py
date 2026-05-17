from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # Database
    database_url: str = "postgresql://postgres:postgres@localhost:5432/glitchhunter"

    # Retailer APIs
    walmart_client_id: str = ""
    walmart_client_secret: str = ""
    bestbuy_api_key: str = ""
    ebay_app_id: str = ""
    ebay_cert_id: str = ""

    # Telegram
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # Detection thresholds
    min_drop_threshold: float = 70.0   # % below normal price
    min_alert_score: float = 80.0      # confidence score 0-100
    scan_interval_minutes: int = 30


settings = Settings()
