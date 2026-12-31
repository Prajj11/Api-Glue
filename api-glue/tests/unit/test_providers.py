"""Direct and Produck provider adapters with mocked HTTP transports only."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from api_glue.config import Settings
from api_glue.core.models import Provider, Transport
from api_glue.providers.base import (
    AmbiguousOutcome,
    AuthBlocked,
    KnownRejection,
    ProviderError,
    RateLimited,
    VerificationFailed,
)
from api_glue.providers.direct import (
    DirectDiscordAdapter,
    DirectGitHubAdapter,
    DirectLinearAdapter,
)
from api_glue.providers.factory import build_adapters
from api_glue.providers.produck import (
    ProduckDiscordAdapter,
    ProduckGitHubAdapter,
    ProduckMCPClient,
)

MARKER = "api-glue/github/99/issue/1234/opened"
TASK_URL = "https://linear.app/fixture/issue/ENG-101"


def _mock_client(handler: Any) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _live_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "app_mode": "live",
        "operator_token": "operator-test-token",
        "github_repository": "fixture/demo",
        "github_repository_id": 123456789,
        "github_webhook_secret": "webhook-secret",
        "linear_api_key": "lin-secret",
        "linear_team_id": "team-1",
        "discord_webhook_url": "https://discord.com/api/webhooks/12345/webhook-token",
        "produck_execution_enabled": False,
    }
    base.update(overrides)
    return Settings(**base)


# ------------------------------------------------------------------ Linear
def test_direct_linear_create_and_verify() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append({"url": str(request.url), "headers": dict(request.headers), "payload": payload})
        if "issueCreate" in payload["query"]:
            return httpx.Response(
                200,
                json={
                    "data": {
                        "issueCreate": {
                            "success": True,
                            "issue": {
                                "id": "issue-uuid",
                                "identifier": "ENG-101",
                                "title": payload["variables"]["title"],
                                "description": payload["variables"]["description"],
                                "url": TASK_URL,
                                "team": {"id": "team-1", "name": "Engineering"},
                            },
                        }
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "data": {
                    "issue": {
                        "id": "issue-uuid",
                        "identifier": "ENG-101",
                        "title": "[GitHub #7] Issue",
                        "description": payload["variables"].get("id", "") if False else f"Marker: {MARKER}",
                        "url": TASK_URL,
                        "team": {"id": "team-1", "name": "Engineering"},
                    }
                }
            },
        )

    settings = _live_settings()
    adapter = DirectLinearAdapter(settings, client=_mock_client(handler))
    receipt = adapter.create_issue(
        effect_key="effect",
        team_alias="engineering",
        title="[GitHub #7] Issue",
        description=f"Marker: {MARKER}",
        marker=MARKER,
        run_id="run",
        step_id="step",
    )
    assert receipt.transport == Transport.DIRECT
    assert receipt.provider_id == "issue-uuid"
    assert receipt.provider_url == TASK_URL
    assert receipt.raw_response["description_marker_present"] is True
    assert seen[0]["url"] == "https://api.linear.app/graphql"
    assert seen[0]["headers"]["authorization"] == "lin-secret"
    assert seen[0]["payload"]["variables"]["teamId"] == "team-1"

    verified = adapter.get_issue(
        "issue-uuid", expected_marker=MARKER, expected_team_alias="engineering", expected_title="[GitHub #7] Issue"
    )
    assert verified.transport == Transport.DIRECT
    assert verified.raw_response["read_back_verified"] is True
    with pytest.raises(VerificationFailed):
        adapter.get_issue(
            "issue-uuid",
            expected_marker=MARKER,
            expected_team_alias="engineering",
            expected_title="Different title",
        )


def test_direct_linear_http_200_graphql_errors_never_look_like_success() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if "issueCreate" in payload["query"]:
            if "partial" in payload["variables"]["title"]:
                return httpx.Response(
                    200,
                    json={
                        "data": {"issueCreate": {"success": False, "issue": None}},
                        "errors": [{"message": "partial mutation error"}],
                    },
                )
            return httpx.Response(200, json={"errors": [{"message": "Unauthorized team"}]})
        return httpx.Response(200, json={"errors": [{"message": "read failed"}]})

    adapter = DirectLinearAdapter(_live_settings(), client=_mock_client(handler))
    with pytest.raises(KnownRejection) as exc:
        adapter.create_issue(
            effect_key="e",
            team_alias="engineering",
            title="normal",
            description="d",
            marker=MARKER,
            run_id="r",
            step_id="s",
        )
    assert exc.value.code == "linear_graphql_error"

    with pytest.raises(AmbiguousOutcome) as exc2:
        adapter.create_issue(
            effect_key="e",
            team_alias="engineering",
            title="partial case",
            description="d",
            marker=MARKER,
            run_id="r",
            step_id="s",
        )
    assert exc2.value.code == "linear_partial_graphql"

    with pytest.raises(ProviderError) as exc3:
        adapter.get_issue("i", expected_marker=MARKER, expected_team_alias="engineering")
    assert exc3.value.code == "linear_read_failed"


def test_direct_linear_status_and_network_error_mapping() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        mode = request.headers.get("X-Test-Mode", "401")
        if mode == "401":
            return httpx.Response(401, json={"message": "bad key"})
        if mode == "429":
            return httpx.Response(429, headers={"Retry-After": "7"}, json={"message": "slow down"})
        if mode == "500":
            return httpx.Response(500, json={"message": "server error"})
        if mode == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(200, json={"data": {"viewer": {"id": "u1", "name": "Tester"}}})

    # We cannot vary mode through the adapter, so use separate handlers.
    adapter_401 = DirectLinearAdapter(_live_settings(), client=_mock_client(handler))
    with pytest.raises(AuthBlocked):
        adapter_401.probe()

    adapter_429 = DirectLinearAdapter(
        _live_settings(),
        client=_mock_client(lambda _request: httpx.Response(429, headers={"Retry-After": "7"})),
    )
    with pytest.raises(RateLimited) as exc:
        adapter_429.create_issue(
            effect_key="e", team_alias="engineering", title="t", description="d", marker=MARKER, run_id="r", step_id="s"
        )
    assert exc.value.retry_after_seconds == 7.0

    adapter_500 = DirectLinearAdapter(
        _live_settings(), client=_mock_client(lambda _request: httpx.Response(500, json={"message": "boom"}))
    )
    with pytest.raises(AmbiguousOutcome):
        adapter_500.create_issue(
            effect_key="e", team_alias="engineering", title="t", description="d", marker=MARKER, run_id="r", step_id="s"
        )
    with pytest.raises(ProviderError):
        adapter_500.get_issue("i", expected_marker=MARKER, expected_team_alias="engineering")

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    adapter_timeout = DirectLinearAdapter(_live_settings(), client=_mock_client(timeout_handler))
    with pytest.raises(AmbiguousOutcome) as exc2:
        adapter_timeout.create_issue(
            effect_key="e", team_alias="engineering", title="t", description="d", marker=MARKER, run_id="r", step_id="s"
        )
    assert exc2.value.code == "linear_response_lost"


def test_direct_linear_missing_credentials_blocks_before_network() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("network must not be called")

    adapter = DirectLinearAdapter(_live_settings(linear_api_key=""), client=_mock_client(handler))
    with pytest.raises(AuthBlocked):
        adapter.probe()


# ------------------------------------------------------------------ Discord
def test_direct_discord_send_and_readback_without_leaking_url() -> None:
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append({"method": request.method, "url": str(request.url), "body": body})
        if request.method == "POST":
            return httpx.Response(
                200,
                json={"id": "msg-1", "channel_id": "chan-1", "content": body["content"]},
            )
        if request.method == "GET" and "/messages/" in request.url.path:
            return httpx.Response(
                200,
                json={"id": "msg-1", "channel_id": "chan-1", "content": f"GitHub issue\n{TASK_URL}\n{MARKER}"},
            )
        return httpx.Response(200, json={"id": "12345", "channel_id": "chan-1", "name": "bugs-webhook"})

    adapter = DirectDiscordAdapter(_live_settings(), client=_mock_client(handler))
    receipt = adapter.send_message(
        effect_key="e",
        channel_alias="bugs",
        content=f"GitHub #7: Issue\n{TASK_URL}\n{MARKER}",
        marker=MARKER,
        task_url=TASK_URL,
        run_id="r",
        step_id="s",
    )
    assert receipt.transport == Transport.DIRECT
    assert receipt.provider_id == "msg-1"
    assert receipt.provider_url is None
    assert calls[0]["method"] == "POST"
    assert calls[0]["url"].endswith("/webhooks/12345/webhook-token?wait=true")
    assert calls[0]["body"]["allowed_mentions"] == {"parse": []}

    verified = adapter.get_message(
        "msg-1", expected_marker=MARKER, expected_task_url=TASK_URL, expected_channel_alias="bugs"
    )
    assert verified.raw_response["read_back_verified"] is True
    assert calls[1]["method"] == "GET"
    assert calls[1]["url"].endswith("/webhooks/12345/webhook-token/messages/msg-1")
    with pytest.raises(VerificationFailed):
        adapter.get_message(
            "msg-1", expected_marker="wrong-marker", expected_task_url=TASK_URL, expected_channel_alias="bugs"
        )
    probe = adapter.probe()
    assert probe["ok"] is True
    assert probe["name"] == "bugs-webhook"


def test_direct_discord_rejection_redacts_webhook_and_prevalidates_length() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            404,
            json={
                "message": "Unknown Webhook https://discord.com/api/webhooks/12345/webhook-token",
                "code": 10015,
            },
        )

    adapter = DirectDiscordAdapter(_live_settings(), client=_mock_client(handler))
    with pytest.raises(KnownRejection) as exc:
        adapter.send_message(
            effect_key="e", channel_alias="bugs", content="x" * 2001, marker=MARKER, task_url=TASK_URL, run_id="r", step_id="s"
        )
    assert exc.value.code == "discord_content_rejected"
    assert calls == 0

    with pytest.raises(KnownRejection) as exc2:
        adapter.send_message(
            effect_key="e", channel_alias="bugs", content="hello", marker=MARKER, task_url=TASK_URL, run_id="r", step_id="s"
        )
    assert exc2.value.code == "discord_webhook_not_found"
    assert "webhook-token" not in exc2.value.detail
    assert "[redacted-url]" in exc2.value.detail
    assert calls == 1


def test_direct_discord_ambiguous_and_rate_limit_responses() -> None:
    adapter_missing_id = DirectDiscordAdapter(
        _live_settings(), client=_mock_client(lambda _request: httpx.Response(200, json={"channel_id": "c"}))
    )
    with pytest.raises(AmbiguousOutcome) as exc:
        adapter_missing_id.send_message(
            effect_key="e", channel_alias="bugs", content="hello", marker=MARKER, task_url=TASK_URL, run_id="r", step_id="s"
        )
    assert exc.value.code == "discord_missing_message_id"

    adapter_429 = DirectDiscordAdapter(
        _live_settings(),
        client=_mock_client(lambda _request: httpx.Response(429, json={"retry_after": 2.5, "message": "wait"})),
    )
    with pytest.raises(RateLimited) as exc2:
        adapter_429.send_message(
            effect_key="e", channel_alias="bugs", content="hello", marker=MARKER, task_url=TASK_URL, run_id="r", step_id="s"
        )
    assert exc2.value.retry_after_seconds == 2.5

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("lost", request=request)

    adapter_timeout = DirectDiscordAdapter(_live_settings(), client=_mock_client(timeout_handler))
    with pytest.raises(AmbiguousOutcome) as exc3:
        adapter_timeout.send_message(
            effect_key="e", channel_alias="bugs", content="hello", marker=MARKER, task_url=TASK_URL, run_id="r", step_id="s"
        )
    assert exc3.value.code == "discord_response_lost"


def test_direct_discord_auth_and_missing_config() -> None:
    with pytest.raises(AuthBlocked):
        DirectDiscordAdapter(_live_settings(discord_webhook_url="")).probe()
    adapter = DirectDiscordAdapter(
        _live_settings(), client=_mock_client(lambda _request: httpx.Response(403, json={"message": "denied"}))
    )
    with pytest.raises(AuthBlocked):
        adapter.probe()


# ------------------------------------------------------------------- GitHub
def test_direct_github_probe_and_issue_read() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("authorization") == "Bearer gh-token"
        if request.url.path.endswith("/issues/7"):
            return httpx.Response(
                200,
                json={
                    "id": 777,
                    "number": 7,
                    "title": "Issue",
                    "body": "Body",
                    "state": "open",
                    "html_url": "https://github.com/fixture/demo/issues/7",
                    "user": {"login": "octocat"},
                    "created_at": "2026-01-01T00:00:00Z",
                },
            )
        return httpx.Response(200, json={"id": 123456789, "full_name": "fixture/demo"})

    adapter = DirectGitHubAdapter(_live_settings(github_read_token="gh-token"), client=_mock_client(handler))
    probe = adapter.probe()
    assert probe["ok"] is True
    assert probe["repository_id"] == 123456789
    issue = adapter.get_issue("demo", 7)
    assert issue["issue_number"] == 7
    assert issue["is_pull_request"] is False
    assert issue["transport"] == "direct"

    with pytest.raises(AuthBlocked):
        DirectGitHubAdapter(_live_settings(github_repository="")).probe()

    failing = DirectGitHubAdapter(
        _live_settings(), client=_mock_client(lambda _request: httpx.Response(401, json={"message": "bad creds"}))
    )
    with pytest.raises(AuthBlocked):
        failing.probe()


# ------------------------------------------------------------------ Produck
class FakeProduckClient:
    def __init__(self, report: dict[str, Any]) -> None:
        self.report = report
        self.executed: list[str] = []

    def probe(self) -> dict[str, Any]:
        return self.report

    def execute(self, code: str) -> dict[str, Any]:
        self.executed.append(code)
        return {"result": {"ok": True, "data": {"id": "prod-1"}}}


def test_produck_mcp_probe_and_auth_blocked_execute() -> None:
    requests_seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests_seen.append(payload)
        assert request.headers["authorization"] == "Bearer prod-token"
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"serverInfo": {"name": "produck"}}})
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": 2, "result": {"tools": [{"name": "search"}, {"name": "execute"}]}},
            )
        name = payload.get("params", {}).get("name")
        if name == "search":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "result": {
                        "structuredContent": {
                            "result": {"total": 2, "providers": [{"id": "github"}, {"id": "discord"}]},
                            "latency_ms": 12,
                        }
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "error": {"code": -32000, "message": "access denied, not authenticated"},
            },
        )

    settings = _live_settings(produck_mcp_token="prod-token", produck_execution_enabled=True)
    client = ProduckMCPClient(settings, client=_mock_client(handler))
    report = client.probe()
    assert report["reachable"] is True
    assert report["tools"] == ["search", "execute"]
    assert report["discovery"]["available"] is True
    assert report["execution"]["available"] is False
    assert report["execution"]["status"] == "auth_blocked"
    assert "prod-token" not in json.dumps(report)
    assert any(item.get("method") == "tools/call" for item in requests_seen)


def test_produck_mcp_not_configured_makes_no_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no network in unconfigured Produck probe")

    client = ProduckMCPClient(_live_settings(produck_mcp_token=""), client=_mock_client(handler))
    report = client.probe()
    assert report["reachable"] is False
    assert report["execution"]["status"] == "not_configured"


def test_produck_adapters_execute_discovered_routes_and_report_transport() -> None:
    results: list[Any] = [
        {
            "result": {
                "ok": True,
                "data": {
                    "id": 777,
                    "number": 7,
                    "title": "Issue",
                    "body": "Body",
                    "state": "open",
                    "html_url": "https://github.com/fixture/demo/issues/7",
                    "user": {"login": "octocat"},
                },
            }
        },
        {
            "result": {
                "ok": True,
                "data": {"id": "msg-produck-1", "channel_id": "chan-1", "content": f"{TASK_URL}\n{MARKER}"},
            }
        },
        {
            "result": {
                "ok": True,
                "data": {"id": "msg-produck-1", "channel_id": "chan-1", "content": f"{TASK_URL}\n{MARKER}"},
            }
        },
    ]

    class ScriptedClient:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def execute(self, code: str) -> dict[str, Any]:
            self.calls.append(code)
            return results[len(self.calls) - 1]

    scripted = ScriptedClient()
    settings = _live_settings(produck_mcp_token="prod-token", produck_execution_enabled=True)
    github_adapter = ProduckGitHubAdapter(settings, client=scripted)  # type: ignore[arg-type]
    discord_adapter = ProduckDiscordAdapter(settings, client=scripted)  # type: ignore[arg-type]
    issue = github_adapter.get_issue("demo", 7)
    assert issue["issue_number"] == 7 and issue["transport"] == "produck"
    receipt = discord_adapter.send_message(
        effect_key="e", channel_alias="bugs", content=f"{TASK_URL}\n{MARKER}", marker=MARKER, task_url=TASK_URL, run_id="r", step_id="s"
    )
    assert receipt.transport == Transport.PRODUCK
    assert receipt.provider_id == "msg-produck-1"
    verified = discord_adapter.get_message(
        "msg-produck-1", expected_marker=MARKER, expected_task_url=TASK_URL, expected_channel_alias="bugs"
    )
    assert verified.transport == Transport.PRODUCK
    assert "github:get:" in scripted.calls[0]
    assert "discord:post:" in scripted.calls[1]
    assert "discord:get:" in scripted.calls[2]


def test_produck_discord_uncertain_error_is_ambiguous_and_auth_propagates() -> None:
    class FailingClient:
        def __init__(self, exc: Exception) -> None:
            self.exc = exc

        def execute(self, code: str) -> dict[str, Any]:
            raise self.exc

    settings = _live_settings(produck_mcp_token="prod-token", produck_execution_enabled=True)
    uncertain = ProduckDiscordAdapter(
        settings,
        client=FailingClient(ProviderError("transport lost", code="produck_transport_error")),  # type: ignore[arg-type]
    )
    with pytest.raises(AmbiguousOutcome):
        uncertain.send_message(
            effect_key="e", channel_alias="bugs", content="hi", marker=MARKER, task_url=TASK_URL, run_id="r", step_id="s"
        )
    blocked = ProduckDiscordAdapter(
        settings,
        client=FailingClient(AuthBlocked("not authenticated")),  # type: ignore[arg-type]
    )
    with pytest.raises(AuthBlocked):
        blocked.send_message(
            effect_key="e", channel_alias="bugs", content="hi", marker=MARKER, task_url=TASK_URL, run_id="r", step_id="s"
        )


def test_transport_policy_selects_produck_only_when_explicitly_enabled() -> None:
    direct = _live_settings()
    assert build_adapters(direct).discord.transport == Transport.DIRECT
    assert build_adapters(direct).github.transport == Transport.DIRECT
    assert build_adapters(direct).linear.transport == Transport.DIRECT

    produck = _live_settings(produck_mcp_token="prod-token", produck_execution_enabled=True)
    assert produck.transport_for(Provider.GITHUB) == Transport.PRODUCK
    assert produck.transport_for(Provider.DISCORD) == Transport.PRODUCK
    assert produck.transport_for(Provider.LINEAR) == Transport.DIRECT
    adapters = build_adapters(produck)
    assert adapters.github.transport == Transport.PRODUCK
    assert adapters.discord.transport == Transport.PRODUCK
    assert adapters.linear.transport == Transport.DIRECT

    unconfigured = _live_settings(produck_mcp_token="", produck_execution_enabled=True)
    assert unconfigured.transport_for(Provider.DISCORD) == Transport.DIRECT


def test_settings_parses_comma_origins_and_blank_repo_id() -> None:
    settings = Settings(allowed_origins="http://a:1, http://b:2", github_repository_id="")  # type: ignore[arg-type]
    assert settings.allowed_origins == ["http://a:1", "http://b:2"]
    assert settings.github_repository_id is None


def test_produck_openrouter_model_client_success_and_auth_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    from api_glue.core.model_client import (
        ModelUnavailable,
        ProduckOpenRouterModelClient,
        model_client_for,
    )

    settings = _live_settings(
        model_provider="produck_openrouter",
        produck_mcp_token="prod-token",
        produck_execution_enabled=True,
    )
    client = model_client_for(settings)
    assert isinstance(client, ProduckOpenRouterModelClient)
    assert client.available is True

    def fake_ok(self: ProduckMCPClient, code: str) -> dict[str, Any]:
        assert "openrouter:post:/chat/completions" in code
        assert "async () =>" in code
        return {
            "result": {
                "status": 200,
                "body": {"choices": [{"message": {"content": '{"ok": true, "decision": "qualify"}'}}]},
            }
        }

    monkeypatch.setattr(ProduckMCPClient, "execute", fake_ok)
    parsed = client.call_json(system="Return JSON", user="Check outage")
    assert parsed == {"ok": True, "decision": "qualify"}

    def fake_auth_blocked(self: ProduckMCPClient, code: str) -> dict[str, Any]:
        del code
        raise AuthBlocked("not connected")

    monkeypatch.setattr(ProduckMCPClient, "execute", fake_auth_blocked)
    with pytest.raises(ModelUnavailable, match="OpenRouter is not connected"):
        client.call_json(system="Return JSON", user="Check outage")
