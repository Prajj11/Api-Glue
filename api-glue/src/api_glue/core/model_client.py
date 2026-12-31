"""Optional live Anthropic adapter. Fixture mode never touches this module's network path."""

from __future__ import annotations

import json
from typing import Any

import httpx

from api_glue.config import Settings
from api_glue.core.models import AppMode


class ModelError(RuntimeError):
    """Base error for live model failures."""

    code = "model_error"


class ModelUnavailable(ModelError):
    """Live model is not configured or unavailable."""

    code = "model_unavailable"


class ModelResponseError(ModelError):
    """Live model returned an invalid or incomplete response."""

    code = "model_invalid_response"


def extract_json_object(text: str) -> dict[str, Any]:
    """Extract a single JSON object from model text."""
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3:
            stripped = "\n".join(lines[1:-1]).strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ModelResponseError("Model response did not contain a JSON object")
    try:
        obj = json.loads(stripped[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ModelResponseError(f"Model returned invalid JSON: {exc.msg}") from exc
    if not isinstance(obj, dict):
        raise ModelResponseError("Model response must be a JSON object")
    return obj


class LiveModelClient:
    """Anthropic Messages API client using HTTPX with explicit timeouts and no retries."""

    provider = "anthropic"

    def __init__(self, settings: Settings, *, timeout_seconds: float = 30.0) -> None:
        self.settings = settings
        self.timeout = httpx.Timeout(
            connect=5.0,
            read=timeout_seconds,
            write=10.0,
            pool=5.0,
        )

    @property
    def available(self) -> bool:
        return self.settings.model_provider == "anthropic" and self.settings.model_available()

    def _endpoint(self) -> str:
        return self.settings.model_base_url.rstrip("/") + "/v1/messages"

    def call_json(self, *, system: str, user: str, max_tokens: int = 900) -> dict[str, Any]:
        """Call the live model and parse one strict JSON object."""
        if not self.available:
            raise ModelUnavailable("Live model is not configured; set MODEL_ID and MODEL_API_KEY")
        assert self.settings.model_api_key is not None
        headers = {
            "x-api-key": self.settings.model_api_key.get_secret_value(),
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        body = {
            "model": self.settings.model_id,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=False) as client:
                response = client.post(self._endpoint(), headers=headers, json=body)
        except httpx.HTTPError as exc:
            raise ModelUnavailable(f"Live model request failed: {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise ModelResponseError(f"Live model returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ModelResponseError("Live model returned non-JSON HTTP body") from exc
        blocks = payload.get("content") if isinstance(payload, dict) else None
        if not isinstance(blocks, list):
            raise ModelResponseError("Live model response missing content blocks")
        texts = [
            block.get("text", "")
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return extract_json_object("\n".join(texts))


class ProduckOpenRouterModelClient:
    """OpenRouter chat-completions client routed through Produck MCP `execute`."""

    provider = "produck_openrouter"
    route_id = "openrouter:post:/chat/completions"

    def __init__(self, settings: Settings, *, timeout_seconds: float = 30.0) -> None:
        self.settings = settings
        self.timeout_seconds = timeout_seconds

    @property
    def available(self) -> bool:
        return self.settings.model_provider == "produck_openrouter" and self.settings.produck_configured()

    def call_json(self, *, system: str, user: str, max_tokens: int = 900) -> dict[str, Any]:
        """Call OpenRouter via Produck MCP and parse one strict JSON object."""
        if not self.available:
            raise ModelUnavailable("Produck OpenRouter is not configured; set PRODUCK_MCP_TOKEN")
        from api_glue.providers.base import AuthBlocked, ProviderError
        from api_glue.providers.produck import ProduckMCPClient

        model = self.settings.model_id or "openai/gpt-4o-mini"
        args = {
            "body": {
                "model": model,
                "max_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        }
        code = (
            "async () => {\n"
            f"  const res = await produck.call({{ route_id: {json.dumps(self.route_id)}, body: {json.dumps(args['body'])} }});\n"
            "  return { status: res?.status, body: res?.body ?? res };\n"
            "}"
        )
        client = ProduckMCPClient(self.settings, timeout_seconds=self.timeout_seconds)
        try:
            wrapper = client.execute(code)
        except AuthBlocked as exc:
            raise ModelUnavailable(
                "OpenRouter is not connected in Produck Dashboard -> Connections."
            ) from exc
        except ProviderError as exc:
            raise ModelUnavailable(f"Produck OpenRouter MCP call failed: {exc.code}") from exc

        result = wrapper.get("result") if isinstance(wrapper, dict) else None
        status = result.get("status") if isinstance(result, dict) else None
        if isinstance(status, int) and status in {401, 403}:
            raise ModelUnavailable(
                "OpenRouter returned HTTP "
                f"{status} via Produck MCP; connect OpenRouter in Produck Dashboard -> Connections."
            )
        if isinstance(status, int) and status >= 400:
            raise ModelResponseError(f"OpenRouter returned HTTP {status} via Produck MCP")
        body = result.get("body") if isinstance(result, dict) else result
        if isinstance(body, str):
            return extract_json_object(body)
        choices = body.get("choices") if isinstance(body, dict) else None
        if not isinstance(choices, list) or not choices:
            raise ModelResponseError("OpenRouter response missing choices")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise ModelResponseError("OpenRouter response missing message content")
        return extract_json_object(content)


ModelClient = LiveModelClient | ProduckOpenRouterModelClient


def model_client_for(settings: Settings) -> ModelClient | None:
    """Return a live client only in live mode with an explicit live model provider."""
    if settings.app_mode == AppMode.FIXTURE:
        return None
    if settings.model_provider == "produck_openrouter":
        return ProduckOpenRouterModelClient(settings)
    if settings.model_provider != "anthropic":
        return None
    return LiveModelClient(settings)
