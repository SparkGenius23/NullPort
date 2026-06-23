from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AAP_", env_file=".env", extra="ignore")

    app_name: str = "Access Automation Platform"
    api_prefix: str = "/api/v1"
    database_url: str = "postgresql+asyncpg://access:access@localhost:5432/access_automation"
    artifact_root: Path = Field(default=Path("var/artifacts"))
    agent_token_header: str = "X-Agent-Token"
    default_job_lease_seconds: int = 300
    auto_create_db: bool = False
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    servicenow_instance_url: str = ""
    servicenow_username: str = ""
    servicenow_password: str = ""
    servicenow_table: str = "incident"
    servicenow_assignment_query: str = "short_descriptionLIKEIAM POC^ORDERBYDESCsys_created_on"
    servicenow_limit: int = 25
    service_now_worker_poll_seconds: int = 10
    slack_enabled: bool = False
    slack_bot_token: str = ""
    slack_app_token: str = ""
    slack_signing_secret: str = ""
    slack_live_feed_channel_id: str = ""
    slack_allowed_requester_ids: str = ""
    slack_outbox_poll_seconds: int = 5
    slack_outbox_max_attempts: int = 5


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
