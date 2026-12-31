"""Application configuration and destination alias mappings."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    """Runtime configuration loaded from environment variables."""

    db_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("API_GLUE_DB_PATH", str(Path(__file__).resolve().parent.parent / "api_glue.db"))
        )
    )
    github_webhook_secret: str = field(
        default_factory=lambda: os.getenv("GITHUB_WEBHOOK_SECRET", "dev-test-webhook-secret")
    )
    live_mode: bool = field(
        default_factory=lambda: os.getenv("API_GLUE_LIVE_MODE", "false").lower() == "true"
    )
    linear_api_key: str | None = field(default_factory=lambda: os.getenv("LINEAR_API_KEY") or None)
    linear_team_id_engineering: str | None = field(
        default_factory=lambda: os.getenv("LINEAR_TEAM_ID_ENGINEERING") or None
    )
    discord_bot_token: str | None = field(default_factory=lambda: os.getenv("DISCORD_BOT_TOKEN") or None)
    discord_channel_id_bugs: str | None = field(
        default_factory=lambda: os.getenv("DISCORD_CHANNEL_ID_BUGS") or None
    )
    github_token: str | None = field(default_factory=lambda: os.getenv("GITHUB_TOKEN") or None)
    produck_api_key: str | None = field(default_factory=lambda: os.getenv("PRODUCK_API_KEY") or None)
    produck_mcp_url: str = field(
        default_factory=lambda: os.getenv("PRODUCK_MCP_URL", "https://agentic.tryproduck.com/mcp")
    )

    @property
    def linear_aliases(self) -> dict[str, str]:
        return {"Engineering": self.linear_team_id_engineering or "team-eng-fixture"}

    @property
    def discord_aliases(self) -> dict[str, str]:
        return {"bugs": self.discord_channel_id_bugs or "chan-bugs-fixture"}


def get_settings() -> Settings:
    return Settings()
