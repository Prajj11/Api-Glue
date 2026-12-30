"""Produck API discovery and interactive endpoint testing service."""

from __future__ import annotations

import json
from typing import Any

from app.adapters.base import AdapterAmbiguousTimeout, AdapterKnownFailure
from app.adapters.produck_mcp import ProduckMcpClient

VERIFIED_CATALOG: list[dict[str, Any]] = [
    {
        "route_id": "github:get:/repos/{owner}/{repo}/issues/{issue_number}",
        "provider": "github",
        "method": "GET",
        "path": "/repos/{owner}/{repo}/issues/{issue_number}",
        "summary": "Get a GitHub issue by owner, repo, and issue number",
        "auth_policy": "managed",
        "auth_status": "connect_required",
        "required_params": ["owner", "repo", "issue_number"],
    },
    {
        "route_id": "discord:post:/channels/{channel_id}/messages",
        "provider": "discord",
        "method": "POST",
        "path": "/channels/{channel_id}/messages",
        "summary": "Post a message to a Discord channel",
        "auth_policy": "managed",
        "auth_status": "connect_required",
        "required_params": ["channel_id", "content"],
    },
    {
        "route_id": "open-meteo-geocoding:get:/v1/search",
        "provider": "open-meteo-geocoding",
        "method": "GET",
        "path": "/v1/search",
        "summary": "Search city coordinates by name (public, no auth)",
        "auth_policy": "public",
        "auth_status": "public",
        "required_params": ["name"],
    },
    {
        "route_id": "open-meteo:get:/v1/forecast",
        "provider": "open-meteo",
        "method": "GET",
        "path": "/v1/forecast",
        "summary": "Get current weather forecast by latitude & longitude (public, no auth)",
        "auth_policy": "public",
        "auth_status": "public",
        "required_params": ["latitude", "longitude"],
    },
    {
        "route_id": "frankfurter:get:/rate/{base}/{quote}",
        "provider": "frankfurter",
        "method": "GET",
        "path": "/rate/{base}/{quote}",
        "summary": "Get latest currency exchange rate between base and quote (public, no auth)",
        "auth_policy": "public",
        "auth_status": "public",
        "required_params": ["base", "quote"],
    },
    {
        "route_id": "coingecko:get:/simple/price",
        "provider": "coingecko",
        "method": "GET",
        "path": "/simple/price",
        "summary": "Get current asset price in target currencies (public, no auth)",
        "auth_policy": "public",
        "auth_status": "public",
        "required_params": ["ids", "vs_currencies"],
    },
]


def discover_apis(query: str, produck_client: ProduckMcpClient | None = None) -> dict[str, Any]:
    """Discover APIs via Produck MCP when available, or verified Produck catalog snapshot."""
    q = query.strip()
    lower = q.lower()
    unsupported_notes: list[str] = []
    if "linear" in lower:
        unsupported_notes.append(
            "Linear is not in Produck's 55-service catalog; Linear steps use fixture or native_http."
        )

    if produck_client is not None:
        try:
            code = f"""async () => {{
  const res = await produck.search({json.dumps(q)});
  return res;
}}"""
            live_res = produck_client.search(code)
            if not live_res.get("error"):
                return {
                    "query": q,
                    "source": "produck_mcp",
                    "live": True,
                    "raw": live_res.get("result", live_res),
                    "routes": [
                        r for r in VERIFIED_CATALOG
                        if any(tok in (r["provider"] + " " + r["summary"]).lower() for tok in lower.split())
                    ] or VERIFIED_CATALOG,
                    "unsupported_notes": unsupported_notes,
                }
        except (AdapterKnownFailure, AdapterAmbiguousTimeout):
            pass

    tokens = [t for t in lower.split() if len(t) > 1]
    matched = [
        r for r in VERIFIED_CATALOG
        if not tokens or any(t in (r["provider"] + " " + r["summary"] + " " + r["route_id"]).lower() for t in tokens)
    ]
    return {
        "query": q,
        "source": "verified_produck_snapshot",
        "live": False,
        "routes": matched or VERIFIED_CATALOG,
        "unsupported_notes": unsupported_notes,
    }


def test_endpoint(
    *,
    route_id: str,
    params: dict[str, Any],
    produck_client: ProduckMcpClient | None = None,
) -> dict[str, Any]:
    """Validate parameters and test an API route via Produck MCP or deterministic fixture."""
    route = next((r for r in VERIFIED_CATALOG if r["route_id"] == route_id), None)
    if not route:
        return {
            "route_id": route_id,
            "mode": "validation_error",
            "status_code": 404,
            "ok": False,
            "error": f"Unknown route_id '{route_id}'. Discover valid routes first.",
            "response": None,
        }

    missing = [p for p in route["required_params"] if not str(params.get(p, "")).strip()]
    if missing:
        return {
            "route_id": route_id,
            "mode": "validation_error",
            "status_code": 400,
            "ok": False,
            "error": f"Missing required parameter(s): {', '.join(missing)}",
            "response": None,
        }

    if produck_client is not None and route["auth_policy"] == "public":
        try:
            code = f"""async () => {{
  return await produck.call({{
    route_id: {json.dumps(route_id)},
    query: {json.dumps(params)}
  }});
}}"""
            res = produck_client.execute(code)
            if not res.get("error"):
                return {
                    "route_id": route_id,
                    "mode": "produck_mcp",
                    "status_code": 200,
                    "ok": True,
                    "error": None,
                    "response": res.get("result", res),
                }
        except (AdapterKnownFailure, AdapterAmbiguousTimeout) as exc:
            return {
                "route_id": route_id,
                "mode": "produck_mcp",
                "status_code": 502,
                "ok": False,
                "error": str(exc),
                "response": None,
            }

    # Deterministic fixture fallback with clear mode label
    if route_id == "open-meteo-geocoding:get:/v1/search":
        city = str(params["name"])
        fixture_resp = {"results": [{"name": city, "latitude": 37.7749, "longitude": -122.4194, "country": "US"}]}
    elif route_id == "open-meteo:get:/v1/forecast":
        fixture_resp = {"latitude": params["latitude"], "longitude": params["longitude"], "current": {"temperature_2m": 18.5, "unit": "C"}}
    elif route_id == "frankfurter:get:/rate/{base}/{quote}":
        base = str(params["base"]).upper()
        quote = str(params["quote"]).upper()
        rate = 0.92 if (base == "USD" and quote == "EUR") else (1.09 if (base == "EUR" and quote == "USD") else 1.0)
        fixture_resp = {"base": base, "quote": quote, "rate": rate}
    elif route_id == "coingecko:get:/simple/price":
        fixture_resp = {str(params["ids"]): {str(params["vs_currencies"]): 129.99}}
    else:
        fixture_resp = {"route_id": route_id, "params": params, "simulated": True}

    return {
        "route_id": route_id,
        "mode": "fixture",
        "status_code": 200,
        "ok": True,
        "error": None,
        "response": fixture_resp,
    }
