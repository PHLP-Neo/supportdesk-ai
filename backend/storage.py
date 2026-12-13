import boto3
from botocore.config import Config
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.config import PROJECT_ROOT


class StorageSettings(BaseSettings):
    storage_endpoint: str = "http://127.0.0.1:8333"
    storage_access_key: str
    storage_secret_key: SecretStr
    storage_bucket: str
    storage_region: str = "us-east-1"

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


def create_storage_client(settings: StorageSettings):
    return boto3.client(
        "s3",
        endpoint_url=settings.storage_endpoint,
        aws_access_key_id=settings.storage_access_key,
        aws_secret_access_key=settings.storage_secret_key.get_secret_value(),
        region_name=settings.storage_region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=15,
            retries={"total_max_attempts": 3},
        ),
    )
