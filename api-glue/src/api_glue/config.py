"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from api_glue.core.models import AppMode, Provider, Transport

DEFAULT_FIXTURE_SECRET = "fixture-webhook-secret"  # noqa: S105 - deterministic offline test secret
DEFAULT_FIXTURE_REPO_ID = 123456789
TEAM_ALIASES: dict[str, str] = {"engineering": "Engineering"}
CHANNEL_ALIASES: dict[str, str] = {"bugs": "bugs"}
REPO_ALIASES: dict[str, str] = {"demo": "demo"}
SUPPORTED_OPERATIONS = frozenset({"linear_create", "discord_send"})


class Settings(BaseSettings):
    """Runtime configuration for the API, worker, and exported project."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_mode: AppMode = AppMode.FIXTURE
    database_path: Path = Path("./var/fixture.sqlite3")
    operator_token: SecretStr | None = None

    github_repository: str = ""
    github_repository_id: int | None = None
    github_webhook_secret: SecretStr | None = None
    github_read_token: SecretStr | None = None

    linear_api_key: SecretStr | None = None
    linear_team_id: str = ""
    linear_team_alias: str = "engineering"

    discord_webhook_url: SecretStr | None = None
    discord_channel_alias: str = "bugs"

    model_provider: Literal["fixture", "anthropic", "produck_openrouter"] = "fixture"
    model_id: str = ""
    model_api_key: SecretStr | None = None
    model_base_url: str = "https://api.anthropic.com"
    model_max_calls: int = Field(default=30, ge=0)

    enable_test_faults: bool = False
    embedded_worker: bool = False
    worker_poll_seconds: float = Field(default=0.5, gt=0)
    lease_seconds: int = Field(default=30, ge=5)
    max_body_bytes: int = Field(default=1_048_576, ge=1024)

    produck_mcp_url: str = "https://agentic.tryproduck.com/mcp"
    produck_mcp_token: SecretStr | None = None
    produck_execution_enabled: bool = False

    allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    @field_validator("github_repository_id", mode="before")
    @classmethod
    def parse_optional_int(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_origins(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, list):
                        return [str(item).strip() for item in parsed if str(item).strip()]
                except json.JSONDecodeError:
                    pass
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def is_fixture(self) -> bool:
        return self.app_mode == AppMode.FIXTURE

    @property
    def is_live(self) -> bool:
        return self.app_mode == AppMode.LIVE

    @property
    def repo_alias(self) -> str:
        return "demo"

    @property
    def team_alias(self) -> str:
        return self.linear_team_alias.lower()

    @property
    def channel_alias(self) -> str:
        return self.discord_channel_alias.lower()

    def webhook_secret(self) -> str:
        if self.github_webhook_secret and self.github_webhook_secret.get_secret_value():
            return self.github_webhook_secret.get_secret_value()
        if self.is_fixture:
            return DEFAULT_FIXTURE_SECRET
        return ""

    def repository_id(self) -> int:
        if self.github_repository_id is not None:
            return self.github_repository_id
        if self.is_fixture:
            return DEFAULT_FIXTURE_REPO_ID
        return 0

    def github_owner_repo(self) -> tuple[str, str] | None:
        if "/" not in self.github_repository:
            return None
        owner, repo = self.github_repository.split("/", 1)
        if not owner or not repo:
            return None
        return owner, repo

    def discord_webhook_parts(self) -> tuple[str, str] | None:
        if not self.discord_webhook_url or not self.discord_webhook_url.get_secret_value():
            return None
        raw = self.discord_webhook_url.get_secret_value()
        path = urlsplit(raw).path.rstrip("/")
        parts = [part for part in path.split("/") if part]
        # /api/webhooks/{id}/{token} or /api/v10/webhooks/{id}/{token}
        if "webhooks" in parts:
            index = parts.index("webhooks")
            if len(parts) >= index + 3:
                return parts[index + 1], parts[index + 2]
        return None

    def produck_configured(self) -> bool:
        return bool(self.produck_mcp_url and self.produck_mcp_token and self.produck_mcp_token.get_secret_value())

    def transport_for(self, provider: Provider) -> Transport:
        if self.is_fixture:
            return Transport.FIXTURE
        if provider == Provider.LINEAR:
            return Transport.DIRECT
        if provider in {Provider.GITHUB, Provider.DISCORD}:
            if self.produck_execution_enabled and self.produck_configured():
                return Transport.PRODUCK
            return Transport.DIRECT
        return Transport.INTERNAL

    def live_missing_settings(self) -> list[str]:
        """Return missing live configuration variable names (never values)."""
        missing: list[str] = []
        if not (self.operator_token and self.operator_token.get_secret_value()):
            missing.append("OPERATOR_TOKEN")
        if not self.webhook_secret():
            missing.append("GITHUB_WEBHOOK_SECRET")
        if not self.repository_id():
            missing.append("GITHUB_REPOSITORY_ID")
        if self.github_owner_repo() is None:
            missing.append("GITHUB_REPOSITORY")
        if not (self.linear_api_key and self.linear_api_key.get_secret_value()):
            missing.append("LINEAR_API_KEY")
        if not self.linear_team_id:
            missing.append("LINEAR_TEAM_ID")
        if self.discord_webhook_parts() is None:
            missing.append("DISCORD_WEBHOOK_URL")
        return missing

    def model_available(self) -> bool:
        if self.model_provider == "produck_openrouter":
            return self.produck_configured()
        return (
            self.model_provider == "anthropic"
            and bool(self.model_id)
            and bool(self.model_api_key and self.model_api_key.get_secret_value())
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
