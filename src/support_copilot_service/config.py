from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["local", "staging", "prod"] = "local"
    log_level: str = "INFO"
    database_url: str
    refund_approval_threshold: Decimal = Decimal("1000.00")
    llm_api_key: SecretStr
    llm_base_url: str
    llm_model: str
    llm_timeout_seconds: float = 15.0
    llm_max_attempts: int = Field(default=3, ge=1)
    embedding_model: str
    embedding_dimensions: int = Field(default=1536, gt=0)


@lru_cache
def get_settings() -> AppSettings:
    return AppSettings()
