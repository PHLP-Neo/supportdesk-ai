from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, AnyHttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    postgres_password: SecretStr

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 55432
    postgres_user: str = "supportdesk"
    postgres_db: str = "supportdesk"

    celery_broker_url: str = "redis://127.0.0.1:6380/0"

    resolution_webhook_url: AnyHttpUrl | None = None
    resolution_webhook_secret: SecretStr | None = None

    session_lifetime_seconds: int = Field(default=28800, gt=0)
    session_cookie_secure: bool = False

    allowed_origins: list[str] = [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ]

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    document_jobs_enabled: bool = False
    visitor_demo_enabled: bool = False
    registration_enabled: bool = False
    classifier_model_path: Path | None = None
    classifier_jobs_enabled: bool = False
    openai_api_key: SecretStr | None = None
    draft_model: str | None = None
    draft_jobs_enabled: bool = False
    knowledge_retrieval_mode: Literal["auto", "pgvector", "hybrid"] = "auto"
    knowledge_index_dir: Path | None = None
    knowledge_embedding_model_dir: Path | None = None
    knowledge_embedding_timeout_seconds: float = Field(default=2.0, gt=0, le=10)

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_sender: str | None = None
    registration_site_url: str | None = None

settings = Settings()
