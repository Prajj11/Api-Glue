"""Produck MCP HTTP runtime client and Discord adapter (search + execute)."""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.adapters.base import (
    AdapterAmbiguousTimeout,
    AdapterKnownFailure,
    ProviderWriteResult,
)
from app.models import TransportType


class ProduckMcpClient:
    """Calls Produck's hosted MCP endpoint (search + execute) over HTTP JSON-RPC."""

    def __init__(
        self,
        *,
        api_key: str,
        mcp_url: str = "https://agentic.tryproduck.com/mcp",
        http_client: httpx.Client | None = None,
    ) -> None:
        self._api_key = api_key
        self._mcp_url = mcp_url
        self._client = http_client

    def _call_tool(self, tool_name: str, code: str) -> dict[str, Any]:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": tool_name,
                "arguments": {"code": code},
            },
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        try:
            if self._client is not None:
                resp = self._client.post(self._mcp_url, headers=headers, json=payload)
            else:
                with httpx.Client(timeout=15.0) as client:
                    resp = client.post(self._mcp_url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise AdapterAmbiguousTimeout(f"Produck MCP {tool_name} timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise AdapterKnownFailure(f"Produck MCP {tool_name} HTTP error: {exc}") from exc

        if resp.status_code == 401:
            raise AdapterKnownFailure(
                "Produck MCP returned HTTP 401. Check PRODUCK_API_KEY and connect the service in Produck."
            )
        if resp.status_code >= 400:
            raise AdapterKnownFailure(f"Produck MCP HTTP {resp.status_code}: {resp.text[:200]}")

        body = resp.json()
        if "error" in body and body["error"]:
            raise AdapterKnownFailure(f"Produck MCP JSON-RPC error: {body['error']}")

        result = body.get("result", {})
        # Standard MCP tool result wraps JSON text in content[0].text
        content = result.get("content")
        if isinstance(content, list) and content and isinstance(content[0], dict) and "text" in content[0]:
            try:
                return json.loads(content[0]["text"])
            except json.JSONDecodeError:
                return {"raw_text": content[0]["text"]}
        return result

    def search(self, code: str) -> dict[str, Any]:
        return self._call_tool("search", code)

    def execute(self, code: str) -> dict[str, Any]:
        return self._call_tool("execute", code)


class ProduckDiscordAdapter:
    """Executes Discord send-and-read via Produck MCP search + execute."""

    transport: TransportType = "produck_mcp"

    def __init__(self, client: ProduckMcpClient) -> None:
        self._client = client

    def send_and_verify_message(
        self,
        *,
        channel_id: str,
        content: str,
        idempotency_key: str,
        simulate_mode: str | None = None,
    ) -> ProviderWriteResult:
        if simulate_mode == "fail":
            raise AdapterKnownFailure("Simulated Discord failure before Produck MCP execute")
        if simulate_mode == "timeout":
            raise AdapterAmbiguousTimeout("Simulated timeout before Produck MCP execute")

        code = f"""async () => {{
  const sent = await produck.call({{
    route_id: "discord:post:/channels/{{channel_id}}/messages",
    path_params: {{ channel_id: {json.dumps(channel_id)} }},
    body: {{ content: {json.dumps(content)} }}
  }});
  const msgId = sent?.id;
  let verified = false;
  if (msgId) {{
    const fetched = await produck.call({{
      route_id: "discord:get:/channels/{{channel_id}}/messages/{{message_id}}",
      path_params: {{ channel_id: {json.dumps(channel_id)}, message_id: String(msgId) }}
    }});
    verified = fetched?.id === msgId;
  }}
  return {{ sent, verified }};
}}"""
        out = self._client.execute(code)
        res = out.get("result", out)
        sent = res.get("sent", {}) if isinstance(res, dict) else {}
        msg_id = str(sent.get("id") or "")
        if not msg_id:
            raise AdapterKnownFailure(f"Produck Discord execute did not return a message ID: {out}")

        guild_id = sent.get("guild_id", "@me")
        url = f"https://discord.com/channels/{guild_id}/{channel_id}/{msg_id}"
        return ProviderWriteResult(
            external_id=msg_id,
            external_url=url,
            transport=self.transport,
            read_back_verified=bool(res.get("verified", False)),
            raw_summary={"id": msg_id, "channel_id": channel_id, "via": "produck_mcp"},
        )
