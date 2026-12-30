"""Adapter selection with explicit transport reporting and no silent fallback."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from api_glue.config import Settings
from api_glue.core.models import Provider, Transport
from api_glue.providers.base import DiscordAdapter, GitHubAdapter, LinearAdapter
from api_glue.providers.direct import (
    DirectDiscordAdapter,
    DirectGitHubAdapter,
    DirectLinearAdapter,
)
from api_glue.providers.fixture import (
    FixtureDiscordAdapter,
    FixtureGitHubAdapter,
    FixtureLinearAdapter,
)
from api_glue.providers.produck import (
    ProduckDiscordAdapter,
    ProduckGitHubAdapter,
    ProduckMCPClient,
)


@dataclass(frozen=True)
class AdapterSet:
    """All provider adapters for one execution context."""

    github: GitHubAdapter
    linear: LinearAdapter
    discord: DiscordAdapter
    settings: Settings

    def transport_for_step(self, provider: Provider) -> Transport:
        """Return the selected adapter transport for display and receipts."""
        if provider == Provider.GITHUB:
            return self.github.transport
        if provider == Provider.LINEAR:
            return self.linear.transport
        return self.discord.transport


def build_adapters(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    produck_client: ProduckMCPClient | None = None,
) -> AdapterSet:
    """Build fixture or live adapters. Live preference is explicit; errors never fall back."""
    if settings.app_mode.value == "fixture":
        return AdapterSet(
            github=FixtureGitHubAdapter(settings.database_path, settings.repo_alias),
            linear=FixtureLinearAdapter(settings.database_path),
            discord=FixtureDiscordAdapter(settings.database_path),
            settings=settings,
        )

    linear: LinearAdapter = DirectLinearAdapter(settings, client=http_client)
    if settings.transport_for(Provider.DISCORD) == Transport.PRODUCK:
        discord: DiscordAdapter = ProduckDiscordAdapter(settings, client=produck_client)
    else:
        discord = DirectDiscordAdapter(settings, client=http_client)
    if settings.transport_for(Provider.GITHUB) == Transport.PRODUCK:
        github: GitHubAdapter = ProduckGitHubAdapter(settings, client=produck_client)
    else:
        github = DirectGitHubAdapter(settings, client=http_client)
    return AdapterSet(github=github, linear=linear, discord=discord, settings=settings)
