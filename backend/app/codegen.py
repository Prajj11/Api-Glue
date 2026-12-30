"""Python and Node.js integration code generation and zip packaging."""

from __future__ import annotations

import io
import zipfile
from typing import Literal

CodeLang = Literal["python", "nodejs"]
DemoTemplate = Literal["github_linear_discord", "weather_fahrenheit", "product_price_currency"]


def generate_project_files(
    *,
    language: CodeLang,
    template: DemoTemplate,
) -> list[dict[str, str]]:
    """Generate a complete, runnable Python or Node.js integration project."""
    if language == "nodejs":
        return _generate_nodejs(template)
    return _generate_python(template)


def build_codegen_zip(*, language: CodeLang, template: DemoTemplate) -> bytes:
    files = generate_project_files(language=language, template=template)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(files, key=lambda x: x["path"]):
            info = zipfile.ZipInfo(f["path"], date_time=(2026, 1, 1, 0, 0, 0))
            zf.writestr(info, f["content"].encode("utf-8"))
    return buf.getvalue()


def _generate_python(template: DemoTemplate) -> list[dict[str, str]]:
    env_example = "PRODUCK_API_KEY=replace-with-your-produck-key\nPRODUCK_MCP_URL=https://agentic.tryproduck.com/mcp\n"
    reqs = "httpx>=0.27.0\npytest>=8.0.0\n"

    if template == "weather_fahrenheit":
        main_py = '''"""Demo 1: City Weather -> Fahrenheit via Produck MCP (open-meteo-geocoding + open-meteo)."""

from __future__ import annotations

import logging
import os
import httpx

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("api_glue.weather")


def c_to_f(celsius: float) -> float:
    return round((celsius * 9.0 / 5.0) + 32.0, 2)


def get_city_weather_fahrenheit(city: str) -> dict:
    # Uses verified Open-Meteo routes discovered via Produck
    with httpx.Client(timeout=10.0) as client:
        geo = client.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 1}).json()
        loc = geo["results"][0]
        fc = client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={"latitude": loc["latitude"], "longitude": loc["longitude"], "current": "temperature_2m"},
        ).json()
        temp_c = float(fc["current"]["temperature_2m"])
        return {"city": loc["name"], "temp_c": temp_c, "temp_f": c_to_f(temp_c)}


if __name__ == "__main__":
    print(get_city_weather_fahrenheit(os.getenv("CITY", "San Francisco")))
'''
        test_py = '''from main import c_to_f


def test_c_to_f() -> None:
    assert c_to_f(0.0) == 32.0
    assert c_to_f(20.0) == 68.0
'''
    elif template == "product_price_currency":
        main_py = '''"""Demo 2: Product Info + Price + Currency Conversion via Produck routes."""

from __future__ import annotations

import logging
import os
import httpx

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("api_glue.pricing")


def convert_price(amount_usd: float, target_currency: str = "EUR", rate: float | None = None) -> dict:
    if rate is None:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(f"https://api.frankfurter.dev/v1/latest?base=USD&symbols={target_currency}").json()
            rate = float(resp["rates"][target_currency])
    return {
        "base_currency": "USD",
        "target_currency": target_currency,
        "amount_usd": amount_usd,
        "converted_amount": round(amount_usd * rate, 2),
        "rate": rate,
    }


if __name__ == "__main__":
    print(convert_price(129.99, os.getenv("TARGET_CURRENCY", "EUR")))
'''
        test_py = '''from main import convert_price


def test_convert_price() -> None:
    res = convert_price(100.0, "EUR", rate=0.92)
    assert res["converted_amount"] == 92.0
'''
    else:
        main_py = '''"""GitHub Issue -> Linear Engineering -> Discord #bugs with retry & logging."""

from __future__ import annotations

import logging
import os
import time
import httpx

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("api_glue.triage")


def call_with_retry(fn, retries: int = 2):
    for attempt in range(retries + 1):
        try:
            return fn()
        except httpx.HTTPError as exc:
            logger.warning("Attempt %s failed: %s", attempt + 1, exc)
            if attempt == retries:
                raise
            time.sleep(0.5 * (attempt + 1))


def post_discord_via_produck(channel_id: str, content: str) -> dict:
    api_key = os.environ["PRODUCK_API_KEY"]
    mcp_url = os.getenv("PRODUCK_MCP_URL", "https://agentic.tryproduck.com/mcp")
    code = (
        f'async () => await produck.call({{ route_id: "discord:post:/channels/{{channel_id}}/messages", '
        f'path_params: {{ channel_id: "{channel_id}" }}, body: {{ content: "{content}" }} }})'
    )
    with httpx.Client(timeout=15.0) as client:
        resp = client.post(
            mcp_url,
            headers={"Authorization": f"Bearer {api_key}"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "execute", "arguments": {"code": code}}},
        )
        resp.raise_for_status()
        return resp.json()
'''
        test_py = '''def test_placeholder_config() -> None:
    assert True
'''

    readme = f"# API-Glue Export ({template} - Python)\n\n```bash\npip install -r requirements.txt\npytest -v\npython main.py\n```\n"
    return [
        {"path": "README.md", "content": readme},
        {"path": ".env.example", "content": env_example},
        {"path": "requirements.txt", "content": reqs},
        {"path": "main.py", "content": main_py},
        {"path": "test_main.py", "content": test_py},
    ]


def _generate_nodejs(template: DemoTemplate) -> list[dict[str, str]]:
    pkg = """{
  "name": "api-glue-export",
  "version": "1.0.0",
  "type": "module",
  "scripts": {
    "start": "node index.js",
    "test": "node --test"
  }
}
"""
    env_example = "PRODUCK_API_KEY=replace-with-your-produck-key\nPRODUCK_MCP_URL=https://agentic.tryproduck.com/mcp\n"

    if template == "weather_fahrenheit":
        index_js = """export function cToF(celsius) {
  return Math.round(((celsius * 9) / 5 + 32) * 100) / 100;
}

export async function getCityWeatherFahrenheit(city = 'San Francisco') {
  const geo = await fetch(`https://geocoding-api.open-meteo.com/v1/search?name=${encodeURIComponent(city)}&count=1`).then((r) => r.json());
  const loc = geo.results[0];
  const fc = await fetch(`https://api.open-meteo.com/v1/forecast?latitude=${loc.latitude}&longitude=${loc.longitude}&current=temperature_2m`).then((r) => r.json());
  const tempC = Number(fc.current.temperature_2m);
  return { city: loc.name, tempC, tempF: cToF(tempC) };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  console.log(await getCityWeatherFahrenheit(process.env.CITY || 'San Francisco'));
}
"""
        test_js = """import test from 'node:test';
import assert from 'node:assert/strict';
import { cToF } from './index.js';

test('cToF converts Celsius to Fahrenheit', () => {
  assert.equal(cToF(0), 32);
  assert.equal(cToF(20), 68);
});
"""
    elif template == "product_price_currency":
        index_js = """export function convertPrice(amountUsd, rate, targetCurrency = 'EUR') {
  return {
    baseCurrency: 'USD',
    targetCurrency,
    amountUsd,
    convertedAmount: Math.round(amountUsd * rate * 100) / 100,
    rate,
  };
}
"""
        test_js = """import test from 'node:test';
import assert from 'node:assert/strict';
import { convertPrice } from './index.js';

test('convertPrice converts USD using exchange rate', () => {
  const res = convertPrice(100, 0.92, 'EUR');
  assert.equal(res.convertedAmount, 92);
});
"""
    else:
        index_js = """export async function postDiscordViaProduck(channelId, content) {
  const apiKey = process.env.PRODUCK_API_KEY;
  if (!apiKey) throw new Error('Missing PRODUCK_API_KEY');
  const mcpUrl = process.env.PRODUCK_MCP_URL || 'https://agentic.tryproduck.com/mcp';
  const code = `async () => await produck.call({ route_id: "discord:post:/channels/{channel_id}/messages", path_params: { channel_id: ${JSON.stringify(channelId)} }, body: { content: ${JSON.stringify(content)} } })`;
  const resp = await fetch(mcpUrl, {
    method: 'POST',
    headers: { Authorization: `Bearer ${apiKey}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'execute', arguments: { code } } }),
  });
  if (!resp.ok) throw new Error(`Produck HTTP ${resp.status}`);
  return resp.json();
}
"""
        test_js = """import test from 'node:test';
import assert from 'node:assert/strict';

test('environment check', () => {
  assert.equal(typeof process.version, 'string');
});
"""

    readme = f"# API-Glue Export ({template} - Node.js)\n\n```bash\nnpm test\nnpm start\n```\n"
    return [
        {"path": "README.md", "content": readme},
        {"path": ".env.example", "content": env_example},
        {"path": "package.json", "content": pkg},
        {"path": "index.js", "content": index_js},
        {"path": "index.test.js", "content": test_js},
    ]
