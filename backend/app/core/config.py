
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    gemini_api_key: str = Field(default="")
    tavily_api_key: str = Field(default="")

    gemini_model: str = "gemini-3.5-flash-lite"

    database_url: str = "sqlite:///./company_intelligence.db"

    # Comma-separated frontend origins
    cors_origins: str = "http://localhost:5173"

    max_run_cost_usd: float = Field(default=0.50, gt=0)
    max_run_time_seconds: int = Field(default=600, gt=0)

    app_name: str = "Company Intelligence Agent"
    app_version: str = "0.1.0"
    debug: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def allowed_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
