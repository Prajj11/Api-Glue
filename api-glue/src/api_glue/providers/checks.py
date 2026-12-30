"""Safe connection and capability checks with honest transport labels."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

from api_glue.config import Settings
from api_glue.core.models import Provider, Transport
from api_glue.providers.base import AuthBlocked, ProviderError, RateLimited
from api_glue.providers.direct import DirectDiscordAdapter, DirectGitHubAdapter, DirectLinearAdapter
from api_glue.providers.factory import build_adapters
from api_glue.providers.produck import ProduckMCPClient
from api_glue.storage.db import reader, transaction, utc_now


def _row(
    *,
    provider: str,
    operation: str,
    label: str,
    transport: str,
    status: str,
    detail: str,
    allowed_account_alias: str | None = None,
    required_permission: str | None = None,
    duration_ms: int | None = None,
    response_class: str | None = None,
    capability_id: str | None = None,
    schema_version: str | None = None,
    sanitized_receipt: dict[str, Any] | None = None,
    next_action: str | None = None,
) -> dict[str, Any]:
    return {
        "provider": provider,
        "operation": operation,
        "label": label,
        "transport": transport,
        "status": status,
        "allowed_account_alias": allowed_account_alias,
        "required_permission": required_permission,
        "last_probe_at": utc_now(),
        "duration_ms": duration_ms,
        "response_class": response_class,
        "capability_id": capability_id,
        "schema_version": schema_version,
        "sanitized_receipt": sanitized_receipt or {},
        "detail": detail,
        "next_action": next_action,
    }


def _persist(path: Path | str, rows: list[dict[str, Any]]) -> None:
    with transaction(path) as conn:
        for row in rows:
            conn.execute(
                "INSERT INTO capability_probes(operation, provider, transport, status, capability_id, "
                "schema_version, allowed_account_alias, last_probe_at, duration_ms, response_class, "
                "sanitized_receipt_json, detail, required_permission, next_action) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row["operation"],
                    row["provider"],
                    row["transport"],
                    row["status"],
                    row["capability_id"],
                    row["schema_version"],
                    row["allowed_account_alias"],
                    row["last_probe_at"],
                    row["duration_ms"],
                    row["response_class"],
                    json.dumps(row["sanitized_receipt"], sort_keys=True),
                    row["detail"],
                    row.get("required_permission"),
                    row.get("next_action"),
                ),
            )


def latest_capabilities(path: Path | str) -> list[dict[str, Any]]:
    """Return the most recent persisted probe for each operation."""
    with reader(path) as conn:
        rows = conn.execute(
            "SELECT * FROM capability_probes WHERE id IN ("
            "SELECT MAX(id) FROM capability_probes GROUP BY operation) ORDER BY id"
        ).fetchall()
    results: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["sanitized_receipt"] = json.loads(item.pop("sanitized_receipt_json") or "{}")
        results.append(item)
    return results


def _fixture_rows(settings: Settings) -> list[dict[str, Any]]:
    rows = [
        _row(
            provider="github",
            operation="github.issues.opened",
            label="GitHub issue trigger",
            transport="internal",
            status="fixture_only",
            detail="Signed synthetic deliveries use local HMAC verification; no GitHub network call is made.",
            allowed_account_alias=settings.repo_alias,
            required_permission="Webhook ingress signature verification (local)",
            next_action="Set APP_MODE=live and configure GITHUB_WEBHOOK_SECRET, GITHUB_REPOSITORY, and GITHUB_REPOSITORY_ID.",
        ),
        _row(
            provider="github",
            operation="github.read_issue",
            label="GitHub issue read",
            transport="fixture",
            status="fixture_only",
            detail="Fixture source adapter is ready; no external GitHub request is made.",
            allowed_account_alias=settings.repo_alias,
            required_permission="Issues: read",
        ),
        _row(
            provider="linear",
            operation="linear.create_issue",
            label="Linear create issue",
            transport="fixture",
            status="fixture_only",
            detail="Fixture Linear adapter creates deterministic ENG-101-style issues with read-back verification.",
            allowed_account_alias=settings.team_alias,
            required_permission="Create issues in the configured team",
        ),
        _row(
            provider="linear",
            operation="linear.read_issue",
            label="Linear read-back verification",
            transport="fixture",
            status="fixture_only",
            detail="Fixture Linear adapter verifies team, title, and source marker by ID.",
            allowed_account_alias=settings.team_alias,
            required_permission="Read issues in the configured team",
        ),
        _row(
            provider="discord",
            operation="discord.send_message",
            label="Discord post notification",
            transport="fixture",
            status="fixture_only",
            detail="Fixture Discord adapter posts to the #bugs test channel and supports labeled test faults.",
            allowed_account_alias=settings.channel_alias,
            required_permission="Send messages to the configured webhook channel",
        ),
        _row(
            provider="discord",
            operation="discord.read_message",
            label="Discord read-back verification",
            transport="fixture",
            status="fixture_only",
            detail="Fixture Discord adapter verifies message ID, channel alias, marker, and Linear link.",
            allowed_account_alias=settings.channel_alias,
            required_permission="Read webhook messages in the configured channel",
        ),
        _row(
            provider="model",
            operation="model.plan_and_classify",
            label="Planner and classifier",
            transport="internal",
            status="fixture_only",
            detail="Deterministic fixture planner/classifier; no live model calls or spend in fixture mode.",
            required_permission="None in fixture mode",
        ),
        _row(
            provider="produck",
            operation="produck.search",
            label="Produck discovery (search)",
            transport="produck",
            status="fixture_only",
            detail="Fixture mode makes no Produck network calls. Live mode probes the hosted MCP server from env config.",
            required_permission="Produck hosted MCP bearer token",
        ),
        _row(
            provider="produck",
            operation="produck.execute",
            label="Produck runtime execution (execute)",
            transport="produck",
            status="fixture_only",
            detail="Produck does not include Linear; fixture mode does not call MCP. Live mode probes execute separately.",
            required_permission="Produck execute authorization and connected provider accounts",
        ),
    ]
    return rows


def run_connection_checks(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    produck_client: ProduckMCPClient | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    """Probe configured read-only capabilities and persist sanitized results."""
    checked_at = utc_now()
    if settings.is_fixture:
        rows = _fixture_rows(settings)
        produck_report = {
            "configured": settings.produck_configured(),
            "reachable": False,
            "tools": [],
            "server_info": {},
            "discovery": {"available": False, "detail": "Skipped in fixture mode to keep it network-free"},
            "execution": {
                "available": False,
                "status": "not_tested_fixture_mode",
                "detail": "Fixture mode never calls Produck MCP.",
            },
        }
    else:
        rows, produck_report = _live_rows(
            settings, http_client=http_client, produck_client=produck_client
        )
    if persist:
        _persist(settings.database_path, rows)
    return {
        "mode": settings.app_mode.value,
        "workspace": "fixture" if settings.is_fixture else "live-test",
        "checked_at": checked_at,
        "transport_policy": {
            "github": settings.transport_for(Provider.GITHUB).value,
            "linear": settings.transport_for(Provider.LINEAR).value,
            "discord": settings.transport_for(Provider.DISCORD).value,
            "note": "Linear always uses the direct GraphQL adapter because Produck does not expose Linear routes.",
        },
        "providers": rows,
        "produck_mcp": produck_report,
    }


def _live_rows(
    settings: Settings,
    *,
    http_client: httpx.Client | None,
    produck_client: ProduckMCPClient | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    gh_transport = settings.transport_for(Provider.GITHUB)
    linear_transport = settings.transport_for(Provider.LINEAR)
    discord_transport = settings.transport_for(Provider.DISCORD)
    github_adapter = DirectGitHubAdapter(settings, client=http_client)
    linear_adapter = DirectLinearAdapter(settings, client=http_client)
    discord_adapter = DirectDiscordAdapter(settings, client=http_client)

    # GitHub signed trigger (local ingress).
    missing_trigger = [name for name in ("GITHUB_WEBHOOK_SECRET", "GITHUB_REPOSITORY_ID", "GITHUB_REPOSITORY") if (name == "GITHUB_WEBHOOK_SECRET" and not settings.webhook_secret()) or (name == "GITHUB_REPOSITORY_ID" and not settings.repository_id()) or (name == "GITHUB_REPOSITORY" and settings.github_owner_repo() is None)]
    rows.append(
        _row(
            provider="github",
            operation="github.issues.opened",
            label="GitHub issue trigger",
            transport="internal",
            status="not_configured" if missing_trigger else "probe_passed",
            allowed_account_alias=settings.github_repository or settings.repo_alias,
            required_permission="Signed webhook delivery to /hooks/github",
            detail=(
                "Missing configuration: " + ", ".join(missing_trigger)
                if missing_trigger
                else "Signed webhook ingress is configured; signature validation is local."
            ),
            next_action=(
                "Set missing GitHub environment variables in .env." if missing_trigger else None
            ),
        )
    )

    # GitHub read.
    if gh_transport == Transport.PRODUCK:
        client = produck_client or ProduckMCPClient(settings, client=http_client)
        started = time.perf_counter()
        try:
            report = client.probe()
            ok = bool(report.get("reachable"))
            rows.append(
                _row(
                    provider="github",
                    operation="github.read_issue",
                    label="GitHub issue read (Produck)",
                    transport="produck",
                    status="probe_passed" if ok else "permission_missing",
                    allowed_account_alias=settings.github_repository or settings.repo_alias,
                    required_permission="GitHub issue read via Produck Connections",
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    response_class="produck_mcp",
                    capability_id="github:get:/repos/{owner}/{repo}/issues/{issue_number}",
                    sanitized_receipt=report,
                    detail="Produck discovery route found; runtime execute is authenticated."
                    if report.get("execution", {}).get("available")
                    else "Produck discovery reached, but runtime execute is unavailable; see produck.execute.",
                    next_action="Authorize Produck execute and connect GitHub in Produck Connections.",
                )
            )
        except (ProviderError, AuthBlocked) as exc:
            rows.append(
                _row(
                    provider="github",
                    operation="github.read_issue",
                    label="GitHub issue read (Produck)",
                    transport="produck",
                    status="permission_missing",
                    allowed_account_alias=settings.github_repository or settings.repo_alias,
                    required_permission="GitHub issue read via Produck Connections",
                    detail=f"{exc.code}: {exc.detail}",
                    next_action="Reconnect Produck MCP credentials.",
                )
            )
    else:
        started = time.perf_counter()
        try:
            result = github_adapter.probe()
            rows.append(
                _row(
                    provider="github",
                    operation="github.read_issue",
                    label="GitHub issue read",
                    transport="direct",
                    status="probe_passed",
                    allowed_account_alias=str(result.get("account_alias") or settings.github_repository),
                    required_permission="Repository metadata/issues read",
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    response_class="200",
                    capability_id="GET /repos/{owner}/{repo}",
                    sanitized_receipt=result,
                    detail="Repository read succeeded; signed webhook delivery is still required for events.",
                )
            )
        except (ProviderError, AuthBlocked, RateLimited) as exc:
            rows.append(
                _row(
                    provider="github",
                    operation="github.read_issue",
                    label="GitHub issue read",
                    transport="direct",
                    status="permission_missing" if isinstance(exc, AuthBlocked) else "unavailable",
                    allowed_account_alias=settings.github_repository or None,
                    required_permission="Repository metadata/issues read",
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    detail=f"{exc.code}: {exc.detail}",
                    next_action="Configure GITHUB_REPOSITORY/GITHUB_READ_TOKEN and re-run the check.",
                )
            )

    # Linear create/read via direct GraphQL (never Produck).
    linear_started = time.perf_counter()
    linear_error: str | None = None
    linear_status = "probe_passed"
    linear_result: dict[str, Any] = {}
    if not (settings.linear_api_key and settings.linear_api_key.get_secret_value()) or not settings.linear_team_id:
        linear_status = "not_configured"
        linear_error = "Missing LINEAR_API_KEY or LINEAR_TEAM_ID"
    else:
        try:
            linear_result = linear_adapter.probe()
            if not linear_result.get("ok"):
                linear_status = "permission_missing"
                linear_error = "Linear viewer probe did not return an account"
        except AuthBlocked as exc:
            linear_status = "permission_missing"
            linear_error = f"{exc.code}: {exc.detail}"
        except (ProviderError, RateLimited) as exc:
            linear_status = "unavailable"
            linear_error = f"{exc.code}: {exc.detail}"
    linear_ms = int((time.perf_counter() - linear_started) * 1000)
    for operation, label, permission, detail in (
        (
            "linear.create_issue",
            "Linear create issue",
            "Create issues in the configured team",
            "Viewer read passed; issue creation is a write and remains untested by this safe probe."
            if linear_status == "probe_passed"
            else (linear_error or "Linear is not ready"),
        ),
        (
            "linear.read_issue",
            "Linear read-back verification",
            "Read issues in the configured team",
            "Viewer read passed; team-scoped issue read is verified only when a real issue is read."
            if linear_status == "probe_passed"
            else (linear_error or "Linear is not ready"),
        ),
    ):
        rows.append(
            _row(
                provider="linear",
                operation=operation,
                label=label,
                transport=linear_transport.value,
                status=linear_status,
                allowed_account_alias=settings.team_alias,
                required_permission=permission,
                duration_ms=linear_ms,
                response_class="200" if linear_status == "probe_passed" else None,
                capability_id="GraphQL issueCreate/issue/teams",
                sanitized_receipt=linear_result if linear_status == "probe_passed" else {},
                detail=detail,
                next_action=(
                    None
                    if linear_status == "probe_passed"
                    else "Set LINEAR_API_KEY and LINEAR_TEAM_ID in .env (direct GraphQL, not Produck)."
                ),
            )
        )

    # Discord.
    if discord_transport == Transport.PRODUCK:
        client = produck_client or ProduckMCPClient(settings, client=http_client)
        started = time.perf_counter()
        if not settings.discord_webhook_parts():
            discord_status = "not_configured"
            discord_detail = "Missing DISCORD_WEBHOOK_URL with a valid webhook ID and token."
            discord_receipt: dict[str, Any] = {}
        else:
            try:
                report = client.probe()
                discord_receipt = report
                if not report.get("reachable"):
                    discord_status = "unavailable"
                    discord_detail = "Produck MCP discovery is not reachable."
                elif not report.get("execution", {}).get("available"):
                    discord_status = "permission_missing"
                    discord_detail = "Produck discovery reached, but runtime execute is unauthorized; Discord writes stay blocked."
                else:
                    discord_status = "configured_untested"
                    discord_detail = "Produck execute is available; connect Discord in Produck Connections and run a test before relying on writes."
            except (ProviderError, AuthBlocked) as exc:
                discord_status = "permission_missing"
                discord_detail = f"{exc.code}: {exc.detail}"
                discord_receipt = {}
        for operation, label, permission in (
            ("discord.send_message", "Discord post notification", "Send messages via Discord route"),
            ("discord.read_message", "Discord read-back verification", "Read webhook messages via Discord route"),
        ):
            rows.append(
                _row(
                    provider="discord",
                    operation=operation,
                    label=label,
                    transport="produck",
                    status=discord_status,
                    allowed_account_alias=settings.channel_alias,
                    required_permission=permission,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    response_class="produck_mcp",
                    capability_id="discord:post:/webhooks/{webhook_id}/{webhook_token}"
                    if operation == "discord.send_message"
                    else "discord:get:/webhooks/{webhook_id}/{webhook_token}/messages/{message_id}",
                    sanitized_receipt=discord_receipt,
                    detail=discord_detail,
                    next_action="Authorize Produck execute, connect Discord in Produck Connections, and configure DISCORD_WEBHOOK_URL."
                    if discord_status != "configured_untested"
                    else "Run an explicitly authorized live test.",
                )
            )
    else:
        started = time.perf_counter()
        if settings.discord_webhook_parts() is None:
            discord_status = "not_configured"
            discord_detail = "Missing DISCORD_WEBHOOK_URL with a valid webhook ID and token."
            discord_result: dict[str, Any] = {}
            discord_response: str | None = None
        else:
            try:
                discord_result = discord_adapter.probe()
                discord_status = "probe_passed"
                discord_detail = "Webhook metadata read succeeded; sending a message remains a write and is untested by this probe."
                discord_response = "200"
            except AuthBlocked as exc:
                discord_status = "permission_missing"
                discord_detail = f"{exc.code}: {exc.detail}"
                discord_result = {}
                discord_response = None
            except (ProviderError, RateLimited) as exc:
                discord_status = "unavailable"
                discord_detail = f"{exc.code}: {exc.detail}"
                discord_result = {}
                discord_response = None
        discord_ms = int((time.perf_counter() - started) * 1000)
        for operation, label, permission in (
            ("discord.send_message", "Discord post notification", "Send messages to the webhook channel"),
            ("discord.read_message", "Discord read-back verification", "Read webhook messages by ID"),
        ):
            rows.append(
                _row(
                    provider="discord",
                    operation=operation,
                    label=label,
                    transport="direct",
                    status=discord_status,
                    allowed_account_alias=settings.channel_alias,
                    required_permission=permission,
                    duration_ms=discord_ms,
                    response_class=discord_response,
                    capability_id="POST/GET Discord incoming webhook",
                    sanitized_receipt=discord_result,
                    detail=discord_detail,
                    next_action=(
                        None
                        if discord_status == "probe_passed"
                        else "Set DISCORD_WEBHOOK_URL to an authorized test channel webhook and re-run the check."
                    ),
                )
            )

    # Model.
    if settings.model_provider == "fixture":
        rows.append(
            _row(
                provider="model",
                operation="model.plan_and_classify",
                label="Planner and classifier",
                transport="internal",
                status="fixture_only",
                detail="Deterministic fixture planner/classifier is active; no live model calls are made.",
                required_permission="None in fixture mode",
            )
        )
    elif settings.model_available():
        rows.append(
            _row(
                provider="model",
                operation="model.plan_and_classify",
                label="Planner and classifier",
                transport="internal",
                status="configured_untested",
                detail="Live Anthropic mode is configured; the connection check does not spend model budget.",
                required_permission="Anthropic Messages API access",
                next_action="Run a plan/preview to verify live model behavior and watch MODEL_MAX_CALLS.",
            )
        )
    else:
        rows.append(
            _row(
                provider="model",
                operation="model.plan_and_classify",
                label="Planner and classifier",
                transport="internal",
                status="not_configured",
                detail="MODEL_PROVIDER=anthropic requires MODEL_ID and MODEL_API_KEY.",
                required_permission="Anthropic Messages API access",
                next_action="Set MODEL_ID and MODEL_API_KEY or switch MODEL_PROVIDER=fixture.",
            )
        )

    # Produck discovery/execution probe.
    client = produck_client or ProduckMCPClient(settings, client=http_client)
    try:
        produck_report = client.probe()
    except (ProviderError, AuthBlocked) as exc:
        produck_report = {
            "configured": settings.produck_configured(),
            "reachable": False,
            "tools": [],
            "discovery": {"available": False},
            "execution": {"available": False, "status": "blocked", "detail": f"{exc.code}: {exc.detail}"},
        }
    if not settings.produck_configured():
        p_status = "not_configured"
        p_detail = "PRODUCK_MCP_TOKEN is not configured; set PRODUCK_MCP_URL and PRODUCK_MCP_TOKEN in local env."
    elif not produck_report.get("reachable"):
        p_status = "unavailable"
        p_detail = str(produck_report.get("error") or "Produck MCP discovery failed")
    else:
        p_status = "probe_passed"
        p_detail = f"Hosted MCP tools discovered: {', '.join(produck_report.get('tools', []))}."
    rows.append(
        _row(
            provider="produck",
            operation="produck.search",
            label="Produck discovery (search)",
            transport="produck",
            status=p_status,
            required_permission="Produck hosted MCP bearer token",
            duration_ms=produck_report.get("latency_ms"),
            response_class="produck_mcp",
            capability_id="tools/search",
            sanitized_receipt=produck_report,
            detail=p_detail,
            next_action=None if p_status == "probe_passed" else "Set PRODUCK_MCP_TOKEN in local env and re-run the check.",
        )
    )
    execution = produck_report.get("execution", {}) if isinstance(produck_report.get("execution"), dict) else {}
    if not settings.produck_configured():
        e_status, e_detail = "not_configured", "Produck execute is not configured."
    elif execution.get("available"):
        e_status, e_detail = "probe_passed", "Produck execute tool accepted a no-op runtime probe; provider routes still depend on connected accounts."
    elif execution.get("status") == "auth_blocked":
        e_status, e_detail = "permission_missing", str(execution.get("detail") or "Produck execute returned 401/403.")
    else:
        e_status, e_detail = "unavailable", str(execution.get("detail") or "Produck execute is unavailable.")
    rows.append(
        _row(
            provider="produck",
            operation="produck.execute",
            label="Produck runtime execution (execute)",
            transport="produck",
            status=e_status,
            required_permission="Produck execute authorization and connected provider accounts",
            duration_ms=execution.get("latency_ms"),
            response_class="produck_mcp",
            capability_id="tools/execute",
            sanitized_receipt={"execution": execution, "tools": produck_report.get("tools", [])},
            detail=e_detail,
            next_action="Authorize Produck execute and connect GitHub/Discord accounts in Produck Connections; Linear remains direct."
            if e_status != "probe_passed"
            else "Connect the specific provider accounts in Produck Connections before live writes.",
        )
    )
    return rows, produck_report


def connection_rows_for_ui(settings: Settings, report: dict[str, Any]) -> list[dict[str, Any]]:
    """Group latest capability output for the UI connection panel."""
    del report
    rows = latest_capabilities(settings.database_path)
    return rows


__all__ = [
    "build_adapters",
    "latest_capabilities",
    "run_connection_checks",
]
