"""Produck hosted MCP client (search + execute) and managed-route adapters."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from api_glue.config import Settings
from api_glue.core.models import Operation, ProviderReceipt, Transport
from api_glue.providers.base import (
    AmbiguousOutcome,
    AuthBlocked,
    DiscordAdapter,
    GitHubAdapter,
    KnownRejection,
    ProviderError,
    RateLimited,
    VerificationFailed,
)

GITHUB_GET_ISSUE_ROUTE = "github:get:/repos/{owner}/{repo}/issues/{issue_number}"
DISCORD_SEND_ROUTE = "discord:post:/webhooks/{webhook_id}/{webhook_token}"
DISCORD_GET_MESSAGE_ROUTE = "discord:get:/webhooks/{webhook_id}/{webhook_token}/messages/{message_id}"


def _parse_mcp_body(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if not stripped:
        return {}
    if stripped.startswith("{"):
        data = json.loads(stripped)
        return data if isinstance(data, dict) else {}
    for line in stripped.splitlines():
        if line.startswith("data:"):
            chunk = line[5:].strip()
            if not chunk or chunk == "[DONE]":
                continue
            data = json.loads(chunk)
            if isinstance(data, dict):
                return data
    raise ProviderError("Produck MCP returned an unexpected response format", code="produck_invalid_response")


class ProduckMCPClient:
    """Minimal Streamable HTTP MCP client for the hosted Produck router.

    Configuration comes exclusively from environment-backed settings:
    PRODUCK_MCP_URL and PRODUCK_MCP_TOKEN. No token is ever logged or returned.
    """

    def __init__(self, settings: Settings, *, client: httpx.Client | None = None, timeout_seconds: float = 30.0) -> None:
        self.settings = settings
        self._client = client
        self.timeout = httpx.Timeout(connect=5.0, read=timeout_seconds, write=10.0, pool=5.0)
        self._session_id: str | None = None
        self._initialized = False
        self.server_info: dict[str, Any] = {}

    def _headers(self) -> dict[str, str]:
        if not self.settings.produck_configured():
            raise AuthBlocked(
                "Produck MCP is not configured; set PRODUCK_MCP_URL and PRODUCK_MCP_TOKEN",
                code="produck_not_configured",
            )
        assert self.settings.produck_mcp_token is not None
        token = self.settings.produck_mcp_token.get_secret_value()
        if not token.lower().startswith("bearer "):
            token = "Bearer " + token
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": token,
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _post(self, payload: dict[str, Any], *, allow_unauthorized: bool = False) -> tuple[int, dict[str, Any]]:
        owns_client = self._client is None
        client = self._client or httpx.Client(timeout=self.timeout, follow_redirects=False)
        try:
            response = client.post(self.settings.produck_mcp_url, headers=self._headers(), json=payload)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderError("Produck MCP request failed due to a network error", code="produck_transport_error") from exc
        finally:
            if owns_client:
                client.close()
        session = response.headers.get("Mcp-Session-Id") or response.headers.get("mcp-session-id")
        if session:
            self._session_id = session
        if response.status_code in {401, 403}:
            if allow_unauthorized:
                return response.status_code, {}
            raise AuthBlocked(
                f"Produck MCP denied access (HTTP {response.status_code}); connect/authorize the hosted server",
                code="produck_auth_blocked",
            )
        if response.status_code == 429:
            raise RateLimited(1.0, "Produck MCP rate limit reached")
        if response.status_code >= 500:
            raise ProviderError(f"Produck MCP returned HTTP {response.status_code}", code="produck_server_error")
        if response.status_code >= 400:
            raise ProviderError(f"Produck MCP returned HTTP {response.status_code}", code="produck_request_error")
        try:
            body = _parse_mcp_body(response.text)
        except (ValueError, json.JSONDecodeError) as exc:
            raise ProviderError("Produck MCP returned invalid JSON", code="produck_invalid_response") from exc
        return response.status_code, body

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "api-glue", "version": "0.1.0"},
            },
        }
        _, body = self._post(payload)
        result = body.get("result")
        if isinstance(result, dict):
            info = result.get("serverInfo")
            if isinstance(info, dict):
                self.server_info = info
        if self._session_id:
            notification = {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
            try:
                self._post(notification)
            except ProviderError:
                pass
        self._initialized = True

    def list_tools(self) -> list[dict[str, Any]]:
        self._ensure_initialized()
        _, body = self._post({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        result = body.get("result") if isinstance(body, dict) else None
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise ProviderError("Produck MCP tools/list returned no tools", code="produck_invalid_response")
        return [tool for tool in tools if isinstance(tool, dict)]

    def call_tool(self, name: str, code: str) -> dict[str, Any]:
        """Call a Produck MCP tool and return the sanitized wrapper result."""
        self._ensure_initialized()
        payload = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": name, "arguments": {"code": code}},
        }
        _, body = self._post(payload)
        if "error" in body:
            error = body.get("error")
            message = str(error.get("message") if isinstance(error, dict) else error)
            lowered = message.lower()
            if "not authenticated" in lowered or "access denied" in lowered or "unauthorized" in lowered:
                raise AuthBlocked(
                    f"Produck MCP tool '{name}' is not authenticated: {message[:160]}",
                    code=f"produck_{name}_unauthenticated",
                )
            raise ProviderError(f"Produck MCP tool '{name}' failed: {message[:160]}", code=f"produck_{name}_error")
        result = body.get("result")
        if not isinstance(result, dict):
            raise ProviderError("Produck MCP tool call returned no result", code="produck_invalid_response")
        if result.get("isError") is True:
            raise ProviderError(f"Produck MCP tool '{name}' returned an error", code=f"produck_{name}_error")
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            if structured.get("error"):
                raise ProviderError(str(structured["error"])[:200], code=f"produck_{name}_error")
            return structured
        content = result.get("content")
        if isinstance(content, list) and content and isinstance(content[0], dict):
            try:
                parsed = json.loads(str(content[0].get("text", "")))
            except json.JSONDecodeError as exc:
                raise ProviderError("Produck MCP returned non-JSON tool content", code="produck_invalid_response") from exc
            if isinstance(parsed, dict):
                return parsed
        raise ProviderError("Produck MCP returned an unexpected tool result", code="produck_invalid_response")

    def search(self, code: str) -> dict[str, Any]:
        return self.call_tool("search", code)

    def execute(self, code: str) -> dict[str, Any]:
        return self.call_tool("execute", code)

    def probe(self) -> dict[str, Any]:
        """Run a safe discovery/runtime capability probe with no provider writes."""
        started = time.perf_counter()
        report: dict[str, Any] = {
            "configured": self.settings.produck_configured(),
            "reachable": False,
            "tools": [],
            "server_info": {},
            "discovery": {"available": False},
            "execution": {"available": False, "status": "untested"},
            "latency_ms": 0,
        }
        if not self.settings.produck_configured():
            report["error"] = "PRODUCK_MCP_TOKEN is not configured"
            report["execution"] = {"available": False, "status": "not_configured"}
            return report
        try:
            tools = self.list_tools()
            report["reachable"] = True
            report["tools"] = [str(tool.get("name")) for tool in tools]
            report["server_info"] = self.server_info
            search = self.search(
                "async () => ({ total: services.length, providers: services.filter(s => "
                "['github','discord','linear','asana','notion'].includes(s.id)).map(s => ({id:s.id,route_count:s.route_count,route_auth_counts:s.route_auth_counts})) })"
            )
            report["discovery"] = {
                "available": True,
                "result": search.get("result"),
                "latency_ms": search.get("latency_ms"),
            }
        except (ProviderError, AuthBlocked) as exc:
            report["error"] = f"{exc.code}: {exc.detail}"
            report["latency_ms"] = int((time.perf_counter() - started) * 1000)
            return report
        try:
            noop = self.execute("async () => ({ ok: true, runtime: 'produck' })")
            report["execution"] = {
                "available": True,
                "status": "tested",
                "result": noop.get("result"),
                "latency_ms": noop.get("latency_ms"),
            }
        except AuthBlocked as exc:
            report["execution"] = {"available": False, "status": "auth_blocked", "detail": exc.detail}
        except ProviderError as exc:
            report["execution"] = {"available": False, "status": "blocked", "detail": f"{exc.code}: {exc.detail}"}
        report["latency_ms"] = int((time.perf_counter() - started) * 1000)
        return report


def _unwrap_execute_result(wrapper: dict[str, Any]) -> Any:
    result = wrapper.get("result")
    if isinstance(result, dict):
        if result.get("ok") is False:
            message = str(result.get("error") or "Produck execute failed")
            lowered = message.lower()
            if "401" in lowered or "unauthorized" in lowered or "connect" in lowered or "auth" in lowered:
                raise AuthBlocked(f"Produck route execution is not authorized: {message[:180]}", code="produck_route_auth")
            raise ProviderError(f"Produck route execution failed: {message[:180]}", code="produck_route_error")
        if "data" in result:
            return result["data"]
        if "response" in result:
            return result["response"]
    return result


def _execute_js(route_id: str, args: dict[str, Any], *, as_write: bool = False) -> str:
    del as_write
    serialized = json.dumps(args, ensure_ascii=True)
    return (
        "async () => {\n"
        "  try {\n"
        f"    const route_id = {json.dumps(route_id)};\n"
        f"    const args = {serialized};\n"
        "    const res = await produck.call({ route_id, ...args });\n"
        "    return { ok: true, data: res };\n"
        "  } catch (e) {\n"
        "    return { ok: false, error: String(e && e.message ? e.message : e) };\n"
        "  }\n"
        "}"
    )


class ProduckGitHubAdapter(GitHubAdapter):
    """GitHub read adapter executing discovered Produck managed routes."""

    transport = Transport.PRODUCK

    def __init__(self, settings: Settings, client: ProduckMCPClient | None = None) -> None:
        self.settings = settings
        self.client = client or ProduckMCPClient(settings)

    def get_issue(self, repo_alias: str, issue_number: int) -> dict[str, object]:
        del repo_alias
        repo = self.settings.github_owner_repo()
        if repo is None:
            raise AuthBlocked("GITHUB_REPOSITORY must be configured as owner/repo")
        owner, name = repo
        code = _execute_js(
            GITHUB_GET_ISSUE_ROUTE,
            {"path_params": {"owner": owner, "repo": name, "issue_number": issue_number}},
        )
        try:
            wrapper = self.client.execute(code)
        except AuthBlocked:
            raise
        except ProviderError as exc:
            raise ProviderError(f"Produck GitHub read failed: {exc.detail}", code=exc.code) from exc
        data = _unwrap_execute_result(wrapper)
        if not isinstance(data, dict) or "id" not in data:
            raise ProviderError("Produck GitHub route returned an unexpected payload", code="produck_invalid_result")
        raw_user = data.get("user")
        user: dict[str, Any] = raw_user if isinstance(raw_user, dict) else {}
        return {
            "repository_id": data.get("repository_id"),
            "issue_id": data.get("id"),
            "issue_number": data.get("number"),
            "title": data.get("title", ""),
            "body": data.get("body") or "",
            "state": data.get("state"),
            "html_url": data.get("html_url"),
            "author_login": user.get("login", "unknown"),
            "created_at": data.get("created_at"),
            "is_pull_request": "pull_request" in data,
            "transport": "produck",
        }

    def probe(self) -> dict[str, object]:
        report = self.client.probe()
        return {
            "ok": bool(report.get("reachable") and report.get("execution", {}).get("available")),
            "response_class": "produck_mcp",
            "detail": "Produck discovery is reachable; runtime execution requires an authenticated execute tool.",
            "produck": report,
        }


class ProduckDiscordAdapter(DiscordAdapter):
    """Discord send/read adapter executing discovered Produck managed routes."""

    transport = Transport.PRODUCK

    def __init__(self, settings: Settings, client: ProduckMCPClient | None = None) -> None:
        self.settings = settings
        self.client = client or ProduckMCPClient(settings)

    def _webhook_params(self) -> tuple[str, str]:
        parts = self.settings.discord_webhook_parts()
        if parts is None:
            raise AuthBlocked("DISCORD_WEBHOOK_URL is not configured with a webhook ID and token")
        return parts

    def send_message(
        self,
        *,
        effect_key: str,
        channel_alias: str,
        content: str,
        marker: str,
        task_url: str,
        run_id: str,
        step_id: str,
        fault: str | None = None,
    ) -> ProviderReceipt:
        del effect_key, run_id, step_id, fault
        if len(content) > 2000:
            raise KnownRejection(
                "Discord content exceeds the 2000-character limit before dispatch",
                code="discord_content_rejected",
            )
        webhook_id, token = self._webhook_params()
        code = _execute_js(
            DISCORD_SEND_ROUTE,
            {
                "path_params": {"webhook_id": webhook_id, "webhook_token": token},
                "query": {"wait": "true"},
                "body": {"content": content, "allowed_mentions": {"parse": []}},
            },
            as_write=True,
        )
        try:
            wrapper = self.client.execute(code)
        except (AuthBlocked, KnownRejection, RateLimited):
            raise
        except ProviderError as exc:
            raise AmbiguousOutcome(
                f"Produck Discord write outcome is unknown after transport/tool failure: {exc.code}",
                code="produck_discord_uncertain",
            ) from exc
        data = _unwrap_execute_result(wrapper)
        if not isinstance(data, dict) or not data.get("id"):
            raise AmbiguousOutcome(
                "Produck Discord route returned no message ID; outcome requires reconciliation",
                code="produck_missing_message_id",
            )
        provider_id = str(data["id"])
        return ProviderReceipt(
            operation=Operation.DISCORD_SEND,
            transport=Transport.PRODUCK,
            provider_id=provider_id,
            provider_url=None,
            raw_response={
                "id": provider_id,
                "channel_id": str(data.get("channel_id") or ""),
                "channel_alias": channel_alias,
                "content": str(data.get("content") or content),
                "marker": marker,
                "task_url": task_url,
                "transport": "produck",
            },
            verified_at=datetime.now(UTC),
        )

    def get_message(
        self,
        provider_id: str,
        *,
        expected_marker: str,
        expected_task_url: str,
        expected_channel_alias: str,
    ) -> ProviderReceipt:
        webhook_id, token = self._webhook_params()
        code = _execute_js(
            DISCORD_GET_MESSAGE_ROUTE,
            {
                "path_params": {
                    "webhook_id": webhook_id,
                    "webhook_token": token,
                    "message_id": provider_id,
                }
            },
        )
        try:
            wrapper = self.client.execute(code)
        except AuthBlocked:
            raise
        except ProviderError as exc:
            raise ProviderError(f"Produck Discord read failed: {exc.detail}", code=exc.code) from exc
        data = _unwrap_execute_result(wrapper)
        if not isinstance(data, dict) or not data.get("id"):
            raise VerificationFailed("Produck Discord route did not return the expected message", code="produck_message_not_found")
        content = str(data.get("content") or "")
        if expected_marker not in content:
            raise VerificationFailed("Discord message marker does not match the expected run marker")
        if expected_task_url not in content:
            raise VerificationFailed("Discord message does not contain the verified Linear link")
        return ProviderReceipt(
            operation=Operation.DISCORD_SEND,
            transport=Transport.PRODUCK,
            provider_id=str(data["id"]),
            provider_url=None,
            raw_response={
                "id": str(data["id"]),
                "channel_id": str(data.get("channel_id") or ""),
                "channel_alias": expected_channel_alias,
                "content": content,
                "marker": expected_marker,
                "task_url": expected_task_url,
                "read_back_verified": True,
                "transport": "produck",
            },
            verified_at=datetime.now(UTC),
        )
