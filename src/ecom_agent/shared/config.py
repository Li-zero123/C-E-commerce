from typing import Literal

from pydantic import AnyHttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CROSSR_", extra="ignore")

    api_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:8000")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    data_mode: Literal["offline"] = "offline"
    database_url: SecretStr | None = None
    demo_token: SecretStr | None = None

