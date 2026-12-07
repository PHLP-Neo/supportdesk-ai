from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    postgres_password: SecretStr

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 55432
    postgres_user: str = "supportdesk"
    postgres_db: str = "supportdesk"

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
