from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    inbox_dir: Path = Field(default=ROOT / "data" / "inbox")
    listed_dir: Path = Field(default=ROOT / "data" / "listed")
    database_path: Path = Field(default=ROOT / "data" / "card2auction.db")

    identify_plugin: str = "toshllm"
    toshllm_base_url: str = "http://127.0.0.1:8080"
    toshllm_api_key: str = "toshllm-local"
    toshllm_model: str = ""

    ebay_sandbox: bool = True
    ebay_app_id: str = ""
    ebay_cert_id: str = ""
    ebay_ru_name: str = ""
    ebay_refresh_token: str = ""
    ebay_fulfillment_policy_id: str = ""
    ebay_payment_policy_id: str = ""
    ebay_return_policy_id: str = ""
    ebay_location_key: str = ""
    ebay_marketplace: str = "EBAY_US"

    auction_start_price: float = 0.99
    auction_duration: str = "Days_7"

    auto_list: bool = True
    watch_poll_seconds: float = 2.0
    stable_seconds: float = 1.5
    pipeline_idle_seconds: float = 2.0
    host: str = "127.0.0.1"
    port: int = 8765

    def ensure_dirs(self) -> None:
        self.inbox_dir.mkdir(parents=True, exist_ok=True)
        self.listed_dir.mkdir(parents=True, exist_ok=True)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
