from typing import Literal
from datetime import date
from decimal import Decimal

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CROSSR_", extra="ignore")

    api_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:8000")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    data_mode: Literal["offline"] = "offline"
    database_url: SecretStr | None = None
    demo_token: SecretStr | None = None
    replenishment_budget_cny: Decimal = Field(default=Decimal("10000"), gt=0)
    replenishment_budget_currency: Literal["CNY"] = "CNY"
    demo_as_of: date = date(2026, 12, 1)
    demo_sku: str = "DEMO-01"
    fallback_safety_days: int | None = Field(default=None, ge=0)

