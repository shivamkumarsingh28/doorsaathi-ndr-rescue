"""Env-driven settings. WHY: one place for all knobs the phases need."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://ndr:ndr@localhost:5432/ndr_rescue"
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_api_key: str = ""
    tms_rate_per_minute: int = 26
    enable_eval_hooks: bool = False
    app_secret_key: str = "change-me"
    opt_out_salt: str = "change-me"
    llm_provider: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    reminder_after_seconds: int = 3600
    auto_outreach_limit: int = 50
    ops_password: str = ""
    brands_dir: str = ""


def get_settings() -> Settings:
    # WHY: fresh read keeps tests isolated via env vars.
    return Settings()
