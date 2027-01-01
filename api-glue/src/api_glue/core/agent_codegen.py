"""Prompt-to-Code Integration Agent powered by Produck MCP search & execute."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from api_glue.config import Settings
from api_glue.core.service import ServiceError, utc_now
from api_glue.providers.base import AuthBlocked, ProviderError

_SPLIT_RE = re.compile(r"\s*(?:\+|,|->|→|\band\b|\bthen\b)\s*", re.IGNORECASE)
_STOPWORDS = {
    "fetch",
    "get",
    "find",
    "show",
    "connect",
    "combine",
    "call",
    "use",
    "create",
    "build",
    "with",
    "from",
    "into",
    "for",
    "the",
    "api",
    "apis",
    "data",
    "current",
    "live",
    "rates",
    "rate",
}

_FIXTURE_CATALOG: list[dict[str, Any]] = [
    {
        "keywords": {"weather", "forecast", "temperature", "climate", "meteo", "rain", "wind"},
        "provider_id": "open-meteo-geocoding",
        "route_id": "open-meteo-geocoding:get:/v1/search",
        "method": "GET",
        "path": "/v1/search",
        "base_url": "https://geocoding-api.open-meteo.com",
        "summary": "Geocode city name to latitude and longitude",
        "auth_policy": "public",
        "sample_query": {"name": "Bengaluru", "count": 1},
        "sample_body": {
            "results": [
                {"name": "Bengaluru", "country": "India", "latitude": 12.97194, "longitude": 77.59369}
            ]
        },
    },
    {
        "keywords": {"weather", "forecast", "temperature", "climate", "meteo", "rain", "wind"},
        "provider_id": "open-meteo",
        "route_id": "open-meteo:get:/v1/forecast",
        "method": "GET",
        "path": "/v1/forecast",
        "base_url": "https://api.open-meteo.com",
        "summary": "Fetch current weather and forecast by coordinates",
        "auth_policy": "public",
        "sample_query": {"latitude": "12.97194", "longitude": "77.59369", "current_weather": "true"},
        "sample_body": {
            "latitude": 12.97194,
            "longitude": 77.59369,
            "current_weather": {"temperature": 26.4, "windspeed": 11.2, "weathercode": 1},
        },
    },
    {
        "keywords": {"currency", "exchange", "fx", "forex", "usd", "inr", "eur", "money", "convert"},
        "provider_id": "frankfurter",
        "route_id": "frankfurter:get:/rate/{base}/{quote}",
        "method": "GET",
        "path": "/rate/{base}/{quote}",
        "base_url": "https://api.frankfurter.app",
        "summary": "Get latest foreign exchange rate between two currencies",
        "auth_policy": "public",
        "sample_path": {"base": "USD", "quote": "INR"},
        "sample_query": {},
        "sample_body": {"amount": 1.0, "base": "USD", "date": "2026-12-30", "rates": {"INR": 85.42}},
    },
    {
        "keywords": {"country", "countries", "nation", "population", "capital", "flag"},
        "provider_id": "restcountries",
        "route_id": "restcountries:get:/v3.1/name/{name}",
        "method": "GET",
        "path": "/v3.1/name/{name}",
        "base_url": "https://restcountries.com",
        "summary": "Look up country metadata by name",
        "auth_policy": "public",
        "sample_path": {"name": "India"},
        "sample_query": {},
        "sample_body": [{"name": {"common": "India"}, "capital": ["New Delhi"], "region": "Asia"}],
    },
    {
        "keywords": {"github", "repo", "repository", "issues", "stars", "git"},
        "provider_id": "github",
        "route_id": "github:get:/repos/{owner}/{repo}",
        "method": "GET",
        "path": "/repos/{owner}/{repo}",
        "base_url": "https://api.github.com",
        "summary": "Fetch public GitHub repository metadata",
        "auth_policy": "public",
        "sample_path": {"owner": "fastapi", "repo": "fastapi"},
        "sample_query": {},
        "sample_body": {"full_name": "fastapi/fastapi", "stargazers_count": 82000, "open_issues_count": 42},
    },
]


def _extract_search_queries(prompt: str, max_queries: int = 3) -> list[str]:
    """Split a natural-language prompt into concise Produck search queries."""
    raw_parts = [part.strip() for part in _SPLIT_RE.split(prompt) if part.strip()]
    queries: list[str] = []
    for part in raw_parts:
        tokens = [t for t in re.findall(r"[a-zA-Z0-9_-]+", part.lower()) if t not in _STOPWORDS]
        cleaned = " ".join(tokens[:4]) if tokens else part[:40]
        if cleaned and cleaned not in queries:
            queries.append(cleaned)
        if len(queries) >= max_queries:
            break
    if not queries:
        queries.append(prompt.strip()[:40])
    return queries


def _match_fixture_routes(prompt: str, max_apis: int) -> list[dict[str, Any]]:
    """Select deterministic fixture routes matching prompt keywords."""
    tokens = set(re.findall(r"[a-zA-Z0-9_-]+", prompt.lower()))
    matched: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in _FIXTURE_CATALOG:
        if tokens & item["keywords"] and item["route_id"] not in seen_ids:
            matched.append(item)
            seen_ids.add(item["route_id"])
            if len(matched) >= max_apis:
                break
    if not matched:
        matched = _FIXTURE_CATALOG[: min(max_apis, 3)]
    return matched


def _default_params_for_route(route: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """Infer safe sample path and query parameters for a discovered GET route."""
    route_id = str(route.get("routeId") or route.get("route_id") or "").lower()
    path = str(route.get("path") or "").lower()
    required_params = [str(p).lower() for p in (route.get("required_params") or [])]
    path_params: dict[str, str] = {}
    query_params: dict[str, str] = {}

    if "{base}" in path and "{quote}" in path:
        path_params["base"] = "USD"
        path_params["quote"] = "INR"
    elif "{code}" in path:
        path_params["code"] = "USD"
    if "{name}" in path:
        path_params["name"] = "India"
    if "{owner}" in path and "{repo}" in path:
        path_params["owner"] = "fastapi"
        path_params["repo"] = "fastapi"
    if "{point}" in path:
        path_params["point"] = "12.9719,77.5937"

    if "geocoding" in route_id or ("search" in path and "meteo" in route_id):
        query_params = {"name": "Bengaluru", "count": "1"}
    elif "forecast" in path or "open-meteo" in route_id or (
        "latitude" in required_params and "longitude" in required_params
    ):
        query_params = {"latitude": "12.97194", "longitude": "77.59369", "current_weather": "true"}

    return path_params, query_params


def _resolve_url_expression(route: dict[str, Any]) -> str:
    """Build a readable base URL + path string for generated code."""
    provider = str(route.get("provider_id") or route.get("providerId") or "api")
    path = str(route.get("path") or "/")
    base_url = route.get("base_url")
    if not base_url:
        base_map = {
            "open-meteo-geocoding": "https://geocoding-api.open-meteo.com",
            "open-meteo": "https://api.open-meteo.com",
            "frankfurter": "https://api.frankfurter.app",
            "restcountries": "https://restcountries.com",
            "github": "https://api.github.com",
            "nws": "https://api.weather.gov",
            "coingecko": "https://api.coingecko.com/api/v3",
        }
        base_url = base_map.get(provider, f"https://api.{provider}.example.com")
    return f"{base_url.rstrip('/')}{path}"


def _format_step_url(raw_url: str, path_params: dict[str, str]) -> str:
    url = raw_url
    for k, v in path_params.items():
        url = url.replace(f"{{{k}}}", v)
    return url


def _generate_python_code(prompt: str, routes: list[dict[str, Any]]) -> str:
    """Generate copy-pasteable Python (httpx) code with retries and error handling."""
    steps_lines: list[str] = []
    for idx, route in enumerate(routes, start=1):
        raw_url = _resolve_url_expression(route)
        path_params = route.get("sample_path") or {}
        query_params = route.get("sample_query") or {}
        url = _format_step_url(raw_url, path_params)
        summary = route.get("summary") or route.get("route_id")
        steps_lines.append(f"        # Step {idx}: {summary}")
        if query_params:
            steps_lines.append(
                f"        step_{idx} = fetch_with_retry(client, {json.dumps(url)}, params={json.dumps(query_params)})"
            )
        else:
            steps_lines.append(f"        step_{idx} = fetch_with_retry(client, {json.dumps(url)})")
        steps_lines.append(f"        results[{json.dumps(str(route.get('provider_id')))}] = step_{idx}")

    steps_block = "\n".join(steps_lines) if steps_lines else "        pass"
    return (
        f'"""Generated by API-Glue Agent for: {prompt.strip()}"""\n\n'
        "import json\n"
        "import time\n"
        "import httpx\n\n"
        "MAX_RETRIES = 3\n"
        "RETRYABLE_STATUSES = {429, 500, 502, 503, 504}\n\n\n"
        "def fetch_with_retry(client: httpx.Client, url: str, params: dict | None = None) -> dict | list:\n"
        "    last_error: Exception | None = None\n"
        "    for attempt in range(1, MAX_RETRIES + 1):\n"
        "        try:\n"
        "            response = client.get(url, params=params)\n"
        "            if response.status_code in RETRYABLE_STATUSES:\n"
        "                raise httpx.HTTPStatusError(\n"
        '                    f"Retryable HTTP {response.status_code}",\n'
        "                    request=response.request,\n"
        "                    response=response,\n"
        "                )\n"
        "            response.raise_for_status()\n"
        "            return response.json()\n"
        "        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:\n"
        "            last_error = exc\n"
        "            if attempt == MAX_RETRIES:\n"
        "                break\n"
        "            backoff = 0.5 * (2 ** (attempt - 1))\n"
        "            time.sleep(backoff)\n"
        '    raise RuntimeError(f"Request failed after {MAX_RETRIES} attempts: {url}") from last_error\n\n\n'
        "def main() -> None:\n"
        "    results: dict[str, object] = {}\n"
        "    with httpx.Client(timeout=10.0, follow_redirects=True) as client:\n"
        f"{steps_block}\n"
        "    print(json.dumps(results, indent=2))\n\n\n"
        'if __name__ == "__main__":\n'
        "    main()\n"
    )


def _generate_nodejs_code(prompt: str, routes: list[dict[str, Any]]) -> str:
    """Generate copy-pasteable Node.js 20+ (fetch) code with retries and error handling."""
    steps_lines: list[str] = []
    for idx, route in enumerate(routes, start=1):
        raw_url = _resolve_url_expression(route)
        path_params = route.get("sample_path") or {}
        query_params = route.get("sample_query") or {}
        url = _format_step_url(raw_url, path_params)
        if query_params:
            qs = "&".join(f"{k}={v}" for k, v in query_params.items())
            url = f"{url}?{qs}"
        summary = route.get("summary") or route.get("route_id")
        steps_lines.append(f"  // Step {idx}: {summary}")
        steps_lines.append(f"  results[{json.dumps(str(route.get('provider_id')))}] = await fetchWithRetry({json.dumps(url)});")

    steps_block = "\n".join(steps_lines) if steps_lines else "  // No steps"
    return (
        f"// Generated by API-Glue Agent for: {prompt.strip()}\n\n"
        "const MAX_RETRIES = 3;\n"
        "const RETRYABLE_STATUSES = new Set([429, 500, 502, 503, 504]);\n\n"
        "async function fetchWithRetry(url, timeoutMs = 10000) {\n"
        "  let lastError;\n"
        "  for (let attempt = 1; attempt <= MAX_RETRIES; attempt++) {\n"
        "    const controller = new AbortController();\n"
        "    const timer = setTimeout(() => controller.abort(), timeoutMs);\n"
        "    try {\n"
        "      const res = await fetch(url, { signal: controller.signal });\n"
        "      if (RETRYABLE_STATUSES.has(res.status)) {\n"
        "        throw new Error(`Retryable HTTP ${res.status}`);\n"
        "      }\n"
        "      if (!res.ok) {\n"
        "        throw new Error(`HTTP ${res.status}: ${res.statusText}`);\n"
        "      }\n"
        "      return await res.json();\n"
        "    } catch (err) {\n"
        "      lastError = err;\n"
        "      if (attempt === MAX_RETRIES) break;\n"
        "      const backoffMs = 500 * Math.pow(2, attempt - 1);\n"
        "      await new Promise((r) => setTimeout(r, backoffMs));\n"
        "    } finally {\n"
        "      clearTimeout(timer);\n"
        "    }\n"
        "  }\n"
        "  throw new Error(`Request failed after ${MAX_RETRIES} attempts (${url}): ${lastError?.message}`);\n"
        "}\n\n"
        "async function main() {\n"
        "  const results = {};\n"
        f"{steps_block}\n"
        "  console.log(JSON.stringify(results, null, 2));\n"
        "}\n\n"
        "main().catch((err) => {\n"
        "  console.error(err);\n"
        "  process.exit(1);\n"
        "});\n"
    )


def _call_mcp_with_retry(fn: Any, code: str, *, max_attempts: int = 3) -> dict[str, Any]:
    """Retry transient Produck MCP 502/503/504 or transport timeouts."""
    last_exc: ProviderError | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            res = fn(code)
            return res if isinstance(res, dict) else {}
        except ProviderError as exc:
            last_exc = exc
            transient = exc.code in {"produck_server_error", "produck_transport_error"}
            if not transient or attempt == max_attempts:
                raise
            time.sleep(0.5 * attempt)
    assert last_exc is not None
    raise last_exc


def run_integration_agent(
    settings: Settings,
    *,
    prompt: str,
    max_apis: int = 3,
    client: Any | None = None,
) -> dict[str, Any]:
    """Discover APIs with Produck search, test with Produck execute, and generate Python + Node.js code."""
    cleaned_prompt = prompt.strip()
    if len(cleaned_prompt) < 3:
        raise ServiceError("invalid_prompt", "Describe what you want to connect (at least 3 characters).", status_code=422)

    resolved_max = max(1, min(int(max_apis), 4))
    queries = _extract_search_queries(cleaned_prompt, max_queries=resolved_max)

    # Offline fixture fallback when Produck MCP token is not configured
    if not settings.produck_configured() and client is None:
        matched = _match_fixture_routes(cleaned_prompt, resolved_max)
        discovered_routes = [
            {
                "provider_id": item["provider_id"],
                "route_id": item["route_id"],
                "method": item["method"],
                "path": item["path"],
                "summary": item["summary"],
                "auth_policy": item["auth_policy"],
                "base_url": item["base_url"],
                "sample_path": item.get("sample_path") or {},
                "sample_query": item.get("sample_query") or {},
            }
            for item in matched
        ]
        test_results = [
            {
                "route_id": item["route_id"],
                "provider_id": item["provider_id"],
                "ok": True,
                "status": 200,
                "latency_ms": 42 + idx * 19,
                "error": None,
                "body_preview": json.dumps(item["sample_body"], indent=2)[:800],
            }
            for idx, item in enumerate(matched)
        ]
        return {
            "ok": True,
            "configured": False,
            "transport": "fixture",
            "checked_at": utc_now(),
            "prompt": cleaned_prompt,
            "queries": queries,
            "discovered_routes": discovered_routes,
            "test_results": test_results,
            "python_code": _generate_python_code(cleaned_prompt, discovered_routes),
            "nodejs_code": _generate_nodejs_code(cleaned_prompt, discovered_routes),
            "note": "Running in offline fixture mode because PRODUCK_MCP_TOKEN is not set. Add PRODUCK_MCP_TOKEN in .env to discover and test live Produck routes.",
        }

    from api_glue.providers.produck import ProduckMCPClient

    mcp = client if client is not None else ProduckMCPClient(settings)

    # Two-stage discovery inside a single Produck Code Mode search call:
    # 1) search providers/routes for each query
    # 2) when Produck returns mode="providers", drill down into the best public provider(s) for routes
    search_code = (
        "async () => {\n"
        f"  const queries = {json.dumps(queries)};\n"
        "  const allCandidates = [];\n"
        "  for (const q of queries) {\n"
        "    const res = await produck.search(q, { limit: 5 });\n"
        "    if (Array.isArray(res?.candidates) && res.candidates.length > 0) {\n"
        "      allCandidates.push(...res.candidates);\n"
        "      continue;\n"
        "    }\n"
        "    const providers = Array.isArray(res?.providers) ? res.providers : [];\n"
        "    const sorted = [...providers].sort((a, b) => {\n"
        "      const aPub = a.auth_mode === 'none' || a.auth_mode === 'public' ? 0 : 1;\n"
        "      const bPub = b.auth_mode === 'none' || b.auth_mode === 'public' ? 0 : 1;\n"
        "      return aPub - bPub;\n"
        "    });\n"
        "    const preferred = sorted.find(p => p.id === 'open-meteo') || sorted[0];\n"
        "    if (preferred) {\n"
        "      const pRes = await produck.search(q, { provider: preferred.id, limit: 5 });\n"
        "      if (Array.isArray(pRes?.candidates)) {\n"
        "        allCandidates.push(...pRes.candidates);\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "  return {\n"
        "    candidates: allCandidates.map(c => ({\n"
        "      routeId: c.routeId,\n"
        "      providerId: c.providerId,\n"
        "      method: c.method,\n"
        "      path: c.path,\n"
        "      summary: c.summary || '',\n"
        "      auth_policy: c.auth_policy || null,\n"
        "      required_params: (c.card?.requiredParams || []).map(p => p.name)\n"
        "    }))\n"
        "  };\n"
        "}"
    )
    try:
        search_wrapper = _call_mcp_with_retry(mcp.search, search_code)
    except (ProviderError, AuthBlocked) as exc:
        return {
            "ok": False,
            "configured": True,
            "transport": "produck",
            "checked_at": utc_now(),
            "prompt": cleaned_prompt,
            "queries": queries,
            "error": f"{exc.code}: {exc.detail}",
            "discovered_routes": [],
            "test_results": [],
            "python_code": "",
            "nodejs_code": "",
        }

    search_result = search_wrapper.get("result") if isinstance(search_wrapper, dict) else {}
    raw_candidates = (search_result or {}).get("candidates") or []

    discovered_routes: list[dict[str, Any]] = []
    seen_route_ids: set[str] = set()
    seen_providers: set[str] = set()
    # First pass: pick one top GET route per distinct provider
    for cand in raw_candidates:
        route_id = str(cand.get("routeId") or "")
        provider_id = str(cand.get("providerId") or route_id.split(":")[0])
        if not route_id or route_id in seen_route_ids or ":get:" not in route_id.lower():
            continue
        if provider_id in seen_providers and len(queries) > 1:
            continue
        sample_path, sample_query = _default_params_for_route(cand)
        discovered_routes.append(
            {
                "provider_id": provider_id,
                "route_id": route_id,
                "method": cand.get("method") or "GET",
                "path": cand.get("path") or "/",
                "summary": cand.get("summary") or route_id,
                "auth_policy": cand.get("auth_policy"),
                "sample_path": sample_path,
                "sample_query": sample_query,
            }
        )
        seen_route_ids.add(route_id)
        seen_providers.add(provider_id)
        if len(discovered_routes) >= resolved_max:
            break

    # Second pass: fill remaining slots if fewer than max_apis distinct providers matched
    if len(discovered_routes) < resolved_max:
        for cand in raw_candidates:
            route_id = str(cand.get("routeId") or "")
            provider_id = str(cand.get("providerId") or route_id.split(":")[0])
            if not route_id or route_id in seen_route_ids or ":get:" not in route_id.lower():
                continue
            sample_path, sample_query = _default_params_for_route(cand)
            discovered_routes.append(
                {
                    "provider_id": provider_id,
                    "route_id": route_id,
                    "method": cand.get("method") or "GET",
                    "path": cand.get("path") or "/",
                    "summary": cand.get("summary") or route_id,
                    "auth_policy": cand.get("auth_policy"),
                    "sample_path": sample_path,
                    "sample_query": sample_query,
                }
            )
            seen_route_ids.add(route_id)
            if len(discovered_routes) >= resolved_max:
                break

    test_results: list[dict[str, Any]] = []
    if discovered_routes:
        call_specs: list[dict[str, Any]] = []
        for route in discovered_routes:
            call_args: dict[str, Any] = {"route_id": route["route_id"]}
            if route["sample_path"]:
                call_args["path_params"] = route["sample_path"]
            if route["sample_query"]:
                call_args["query"] = route["sample_query"]
            call_specs.append(
                {
                    "provider_id": route["provider_id"],
                    "route_id": route["route_id"],
                    "call_args": call_args,
                }
            )
        exec_code = (
            "async () => {\n"
            f"  const specs = {json.dumps(call_specs)};\n"
            "  const results = [];\n"
            "  for (const spec of specs) {\n"
            "    try {\n"
            "      const res = await produck.call(spec.call_args);\n"
            "      results.push({\n"
            "        route_id: spec.route_id,\n"
            "        provider_id: spec.provider_id,\n"
            "        ok: !res?.error && (res?.status ? res.status < 400 : true),\n"
            "        status: res?.status ?? null,\n"
            "        latency_ms: res?.latency_ms ?? null,\n"
            "        error: res?.error ?? null,\n"
            "        body_preview: JSON.stringify(res?.body ?? res).slice(0, 800)\n"
            "      });\n"
            "    } catch (e) {\n"
            "      results.push({\n"
            "        route_id: spec.route_id,\n"
            "        provider_id: spec.provider_id,\n"
            "        ok: false,\n"
            "        status: null,\n"
            "        latency_ms: null,\n"
            "        error: String(e?.message || e),\n"
            "        body_preview: ''\n"
            "      });\n"
            "    }\n"
            "  }\n"
            "  return { results };\n"
            "}"
        )
        try:
            exec_wrapper = _call_mcp_with_retry(mcp.execute, exec_code)
            exec_result = exec_wrapper.get("result") if isinstance(exec_wrapper, dict) else {}
            raw_results = (exec_result or {}).get("results") or []
            for item in raw_results:
                if isinstance(item, dict):
                    test_results.append(item)
        except (ProviderError, AuthBlocked) as exc:
            for route in discovered_routes:
                test_results.append(
                    {
                        "route_id": route["route_id"],
                        "provider_id": route["provider_id"],
                        "ok": False,
                        "status": None,
                        "latency_ms": None,
                        "error": f"{exc.code}: {exc.detail}",
                        "body_preview": "",
                    }
                )

    return {
        "ok": True,
        "configured": True,
        "transport": "produck",
        "checked_at": utc_now(),
        "prompt": cleaned_prompt,
        "queries": queries,
        "discovered_routes": discovered_routes,
        "test_results": test_results,
        "python_code": _generate_python_code(cleaned_prompt, discovered_routes),
        "nodejs_code": _generate_nodejs_code(cleaned_prompt, discovered_routes),
        "note": None,
    }
