"""Unit tests for the Prompt-to-Code Integration Agent."""

from __future__ import annotations

from typing import Any

from api_glue.config import Settings
from api_glue.core.agent_codegen import run_integration_agent
from api_glue.providers.base import ProviderError


class _FakeProduckMCPClient:
    def __init__(self, *, fail_first_search: bool = False) -> None:
        self.search_calls: list[str] = []
        self.execute_calls: list[str] = []
        self.fail_first_search = fail_first_search

    def search(self, code: str) -> dict[str, Any]:
        self.search_calls.append(code)
        if self.fail_first_search and len(self.search_calls) == 1:
            raise ProviderError("Produck MCP returned HTTP 504", code="produck_server_error")
        return {
            "result": {
                "candidates": [
                    {
                        "routeId": "open-meteo:get:/v1/forecast",
                        "providerId": "open-meteo",
                        "method": "GET",
                        "path": "/v1/forecast",
                        "summary": "Weather forecast",
                        "auth_policy": "public",
                        "required_params": ["latitude", "longitude"],
                    },
                    {
                        "routeId": "frankfurter:get:/rate/{base}/{quote}",
                        "providerId": "frankfurter",
                        "method": "GET",
                        "path": "/rate/{base}/{quote}",
                        "summary": "Exchange rate",
                        "auth_policy": "public",
                        "required_params": ["base", "quote"],
                    },
                ]
            }
        }

    def execute(self, code: str) -> dict[str, Any]:
        self.execute_calls.append(code)
        return {
            "result": {
                "results": [
                    {
                        "route_id": "open-meteo:get:/v1/forecast",
                        "provider_id": "open-meteo",
                        "ok": True,
                        "status": 200,
                        "latency_ms": 55,
                        "error": None,
                        "body_preview": '{"current_weather": {"temperature": 26.4}}',
                    },
                    {
                        "route_id": "frankfurter:get:/rate/{base}/{quote}",
                        "provider_id": "frankfurter",
                        "ok": True,
                        "status": 200,
                        "latency_ms": 62,
                        "error": None,
                        "body_preview": '{"rates": {"INR": 85.42}}',
                    },
                ]
            }
        }


def test_agent_offline_fixture_generates_python_and_nodejs() -> None:
    settings = Settings(app_mode="fixture", produck_mcp_token=None)
    result = run_integration_agent(settings, prompt="fetch weather + currency rates", max_apis=3)

    assert result["ok"] is True
    assert result["transport"] == "fixture"
    assert len(result["discovered_routes"]) >= 2
    assert all(item["ok"] and item["status"] == 200 for item in result["test_results"])
    assert "fetch_with_retry" in result["python_code"]
    assert "MAX_RETRIES = 3" in result["python_code"]
    assert "fetchWithRetry" in result["nodejs_code"]
    assert "RETRYABLE_STATUSES" in result["nodejs_code"]


def test_agent_live_produck_search_and_execute_with_retry() -> None:
    settings = Settings(app_mode="fixture", produck_mcp_token=None)
    fake_client = _FakeProduckMCPClient(fail_first_search=True)
    result = run_integration_agent(
        settings,
        prompt="fetch weather + currency rates",
        max_apis=2,
        client=fake_client,
    )

    assert result["ok"] is True
    assert result["transport"] == "produck"
    assert len(fake_client.search_calls) == 2
    assert len(fake_client.execute_calls) == 1
    assert [r["provider_id"] for r in result["discovered_routes"]] == ["open-meteo", "frankfurter"]
    assert all(item["ok"] and item["status"] == 200 for item in result["test_results"])
    assert "https://api.open-meteo.com/v1/forecast" in result["python_code"]
    assert "https://api.frankfurter.app/rate/USD/INR" in result["nodejs_code"]
