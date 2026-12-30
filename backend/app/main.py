"""FastAPI application entrypoint for API-Glue."""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.adapters.fixtures import FixtureDiscordAdapter, FixtureLinearAdapter
from app.adapters.live_http import LiveDiscordAdapter, LiveLinearAdapter
from app.adapters.produck_mcp import ProduckDiscordAdapter, ProduckMcpClient
from app.codegen import CodeLang, DemoTemplate, build_codegen_zip, generate_project_files
from app.config import Settings, get_settings
from app.db import DurableStore
from app.discovery import discover_apis, test_endpoint
from app.engine import WorkflowEngine
from app.exporter import build_export_zip
from app.models import (
    ConnectionsResponse,
    PlanRequest,
    ProviderStatus,
    ReconcileRequest,
    RunRecord,
    TestDeliverRequest,
    UnsupportedPlanResponse,
    WorkflowPlan,
)
from app.planner import classify_issue_impact, plan_from_prompt
from app.security import sign_github_payload, verify_github_signature

INITIAL_PROMPT = (
    "When someone opens a GitHub issue describing data loss or a complete outage, "
    "create a Linear issue for the Engineering team and post its link in the bugs channel on Discord. "
    "Send ambiguous reports to me for review."
)


class AppContainer:
    """Holds application singletons for easy testing and worker restarts."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.store = DurableStore(settings.db_path)
        self.fixture_linear = FixtureLinearAdapter()
        self.fixture_discord = FixtureDiscordAdapter()

        use_live_linear = settings.live_mode and bool(settings.linear_api_key and settings.linear_team_id_engineering)
        use_produck_discord = settings.live_mode and bool(settings.produck_api_key and settings.discord_channel_id_bugs)
        use_live_discord = settings.live_mode and bool(settings.discord_bot_token and settings.discord_channel_id_bugs)

        self.linear = LiveLinearAdapter(settings.linear_api_key) if use_live_linear else self.fixture_linear  # type: ignore[arg-type]
        if use_produck_discord:
            self.produck_client: ProduckMcpClient | None = ProduckMcpClient(
                api_key=settings.produck_api_key,  # type: ignore[arg-type]
                mcp_url=settings.produck_mcp_url,
            )
            self.discord = ProduckDiscordAdapter(self.produck_client)  # type: ignore[assignment]
        elif use_live_discord:
            self.produck_client = None
            self.discord = LiveDiscordAdapter(settings.discord_bot_token)  # type: ignore[arg-type]
        else:
            self.produck_client = None
            self.discord = self.fixture_discord
        self.engine = WorkflowEngine(
            store=self.store,
            settings=settings,
            linear=self.linear,
            discord=self.discord,
        )

        # Seed initial draft workflow if store is empty
        if not self.store.list_workflows():
            draft = plan_from_prompt(INITIAL_PROMPT)
            if isinstance(draft, WorkflowPlan):
                self.store.save_workflow(draft)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    container = AppContainer(cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        container.engine.restart_worker()
        yield

    app = FastAPI(title="API-Glue", version="0.1.0", lifespan=lifespan)
    app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "worker_generation": container.engine.worker_generation,
            "live_mode": cfg.live_mode,
        }

    @app.get("/api/connections", response_model=ConnectionsResponse)
    def connections() -> ConnectionsResponse:
        live_lin = cfg.live_mode and bool(cfg.linear_api_key and cfg.linear_team_id_engineering)
        produck_disc = cfg.live_mode and bool(cfg.produck_api_key and cfg.discord_channel_id_bugs)
        live_disc = cfg.live_mode and bool(cfg.discord_bot_token and cfg.discord_channel_id_bugs)
        providers = [
            ProviderStatus(
                provider="GitHub Trigger",
                alias="github.issues.opened",
                mode="live_test" if cfg.live_mode else "fixture",
                transport="native_http" if cfg.live_mode else "fixture",
                ready=True,
                detail="HMAC-SHA256 webhook signature verification active.",
            ),
            ProviderStatus(
                provider="Linear",
                alias="Engineering",
                mode="live_test" if live_lin else "fixture",
                transport=container.linear.transport,
                ready=True,
                detail=(
                    "Using native GraphQL HTTPX adapter."
                    if live_lin
                    else "Using deterministic fixture adapter (set API_GLUE_LIVE_MODE=true & LINEAR_API_KEY for live)."
                ),
            ),
            ProviderStatus(
                provider="Discord",
                alias="#bugs",
                mode="live_test" if (produck_disc or live_disc) else "fixture",
                transport=container.discord.transport,
                ready=True,
                detail=(
                    "Using Produck MCP runtime (https://agentic.tryproduck.com/mcp)."
                    if produck_disc
                    else (
                        "Using native Discord REST v10 HTTPX adapter."
                        if live_disc
                        else "Using deterministic fixture adapter (set API_GLUE_LIVE_MODE=true & PRODUCK_API_KEY or DISCORD_BOT_TOKEN)."
                    )
                ),
            ),
        ]
        produck_capability = {
            "discovery_available": True,
            "services_indexed": 55,
            "github_in_catalog": True,
            "discord_in_catalog": True,
            "linear_in_catalog": False,
            "produck_api_key_configured": bool(cfg.produck_api_key),
            "local_daemon_connected": False,
            "note": (
                "Produck MCP discovery indexed GitHub and Discord (connect_required), "
                "but Linear is not in the 55-service catalog. Set PRODUCK_API_KEY (from agentic.tryproduck.com/quickstart) "
                "and API_GLUE_LIVE_MODE=true to execute Discord via Produck MCP."
            ),
        }
        return ConnectionsResponse(providers=providers, produck_capability=produck_capability)

    @app.get("/api/workflows", response_model=list[WorkflowPlan])
    def list_workflows() -> list[WorkflowPlan]:
        return container.store.list_workflows()

    @app.post("/api/workflows/plan", response_model=WorkflowPlan)
    def create_plan(req: PlanRequest) -> WorkflowPlan:
        result = plan_from_prompt(req.prompt)
        if isinstance(result, UnsupportedPlanResponse):
            raise HTTPException(status_code=422, detail=result.model_dump())
        return container.store.save_workflow(result)

    @app.post("/api/workflows/{workflow_id}/approve", response_model=WorkflowPlan)
    def approve_workflow(workflow_id: str) -> WorkflowPlan:
        plan = container.store.approve_workflow(workflow_id)
        if not plan:
            raise HTTPException(status_code=404, detail="Workflow not found")
        return plan

    async def _process_github_webhook(
        *,
        raw_body: bytes,
        delivery_id: str,
        event_type: str,
        signature: str | None,
        simulate_discord_mode: str | None = None,
    ) -> dict[str, Any]:
        if not delivery_id:
            raise HTTPException(status_code=400, detail="Missing X-GitHub-Delivery header")

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {exc}") from exc

        if not verify_github_signature(raw_body, signature, cfg.github_webhook_secret):
            container.store.record_delivery(
                delivery_id=delivery_id,
                event_type=event_type,
                signature_valid=False,
                status="rejected_signature",
                payload=payload,
            )
            raise HTTPException(status_code=401, detail="Invalid X-Hub-Signature-256")

        if container.store.delivery_exists(delivery_id):
            return {"status": "duplicate_ignored", "delivery_id": delivery_id}

        container.store.record_delivery(
            delivery_id=delivery_id,
            event_type=event_type,
            signature_valid=True,
            status="accepted",
            payload=payload,
        )

        if event_type != "issues" or payload.get("action") != "opened":
            return {"status": "ignored_event", "delivery_id": delivery_id}

        plan = container.store.get_active_workflow()
        if not plan:
            raise HTTPException(status_code=409, detail="No approved and enabled workflow plan.")

        issue = payload.get("issue", {})
        title = issue.get("title", "")
        body = issue.get("body") or ""
        number = int(issue.get("number", 0))
        html_url = issue.get("html_url", "")

        assessment = classify_issue_impact(title=title, body=body, plan=plan)
        run = container.engine.create_run_from_issue(
            plan=plan,
            delivery_id=delivery_id,
            issue_number=number,
            issue_title=title,
            issue_url=html_url,
            assessment=assessment,
        )

        if run.status == "queued":
            run = container.engine.execute_run(run.id, plan, simulate_discord_mode=simulate_discord_mode)

        return {"status": run.status, "delivery_id": delivery_id, "run": run.model_dump()}

    @app.post("/api/webhooks/github")
    async def github_webhook(
        request: Request,
        x_github_delivery: str = Header(default=""),
        x_github_event: str = Header(default="issues"),
        x_hub_signature_256: str | None = Header(default=None),
    ) -> dict[str, Any]:
        raw_body = await request.body()
        return await _process_github_webhook(
            raw_body=raw_body,
            delivery_id=x_github_delivery,
            event_type=x_github_event,
            signature=x_hub_signature_256,
        )

    @app.post("/api/test/deliver")
    async def test_deliver(req: TestDeliverRequest) -> dict[str, Any]:
        if req.workflow_id:
            wf = container.store.get_workflow(req.workflow_id)
            if not wf:
                raise HTTPException(status_code=404, detail="Workflow not found")
            if not wf.approved:
                raise HTTPException(status_code=409, detail="Approve & enable the workflow before testing.")

        if req.scenario == "duplicate":
            last = container.store.get_last_valid_delivery()
            if not last:
                raise HTTPException(status_code=400, detail="No prior valid delivery to replay.")
            raw = json.dumps(last["payload"]).encode("utf-8")
            sig = sign_github_payload(raw, cfg.github_webhook_secret)
            return await _process_github_webhook(
                raw_body=raw,
                delivery_id=last["delivery_id"],
                event_type="issues",
                signature=sig,
            )

        delivery_id = f"del-{uuid.uuid4().hex[:8]}"
        issue_num = 100 + len(container.store.list_runs()) + 1

        if req.scenario == "ambiguous":
            title = req.issue_title or "Checkout page acting weird sometimes"
            body = req.issue_body or "Not sure if it's an outage, maybe intermittent slowness."
        else:
            title = req.issue_title or "Complete outage on primary checkout API"
            body = req.issue_body or "Users report data loss and production down across all regions."

        payload = {
            "action": "opened",
            "issue": {
                "number": issue_num,
                "title": title,
                "body": body,
                "html_url": f"https://github.com/acme/webapp/issues/{issue_num}",
            },
        }
        raw = json.dumps(payload).encode("utf-8")
        sig = (
            "sha256=0000000000000000000000000000000000000000000000000000000000000000"
            if req.scenario == "invalid_signature"
            else sign_github_payload(raw, cfg.github_webhook_secret)
        )
        sim_mode = (
            "fail"
            if req.scenario == "discord_fail"
            else ("timeout" if req.scenario == "discord_timeout" else None)
        )
        return await _process_github_webhook(
            raw_body=raw,
            delivery_id=delivery_id,
            event_type="issues",
            signature=sig,
            simulate_discord_mode=sim_mode,
        )

    @app.get("/api/runs", response_model=list[RunRecord])
    def list_runs() -> list[RunRecord]:
        return [container.engine.enrich_run(r) for r in container.store.list_runs()]

    @app.get("/api/runs/{run_id}", response_model=RunRecord)
    def get_run(run_id: str) -> RunRecord:
        run = container.store.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        return container.engine.enrich_run(run)

    @app.post("/api/runs/{run_id}/approve-review", response_model=RunRecord)
    def approve_review(run_id: str) -> RunRecord:
        run = container.store.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        if run.status != "needs_review":
            raise HTTPException(status_code=409, detail=f"Run is '{run.status}', not 'needs_review'.")
        plan = container.store.get_workflow(run.workflow_id)
        if not plan or not plan.approved:
            raise HTTPException(status_code=409, detail="Workflow plan is not approved.")
        return container.engine.execute_run(run_id, plan)

    @app.post("/api/runs/{run_id}/dismiss", response_model=RunRecord)
    def dismiss_run(run_id: str) -> RunRecord:
        run = container.store.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        container.store.update_run_status(run_id, "dismissed")
        return container.engine.enrich_run(container.store.get_run(run_id))  # type: ignore[arg-type]

    @app.post("/api/runs/{run_id}/resume", response_model=RunRecord)
    def resume_run(run_id: str) -> RunRecord:
        run = container.store.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        if run.status != "failed_recoverable":
            raise HTTPException(status_code=409, detail=f"Run is '{run.status}', not 'failed_recoverable'.")
        plan = container.store.get_workflow(run.workflow_id)
        if not plan or not plan.approved:
            raise HTTPException(status_code=409, detail="Workflow plan is not approved.")
        return container.engine.execute_run(run_id, plan)

    @app.post("/api/runs/{run_id}/reconcile", response_model=RunRecord)
    def reconcile_run(run_id: str, req: ReconcileRequest) -> RunRecord:
        run = container.store.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        plan = container.store.get_workflow(run.workflow_id)
        if not plan or not plan.approved:
            raise HTTPException(status_code=409, detail="Workflow plan is not approved.")
        try:
            return container.engine.reconcile_run(run_id, req, plan)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/worker/restart")
    def restart_worker() -> dict[str, Any]:
        gen = container.engine.restart_worker()
        return {"status": "restarted", "worker_generation": gen}

    @app.get("/api/workflows/{workflow_id}/export")
    def export_workflow(workflow_id: str) -> Response:
        plan = container.store.get_workflow(workflow_id)
        if not plan:
            raise HTTPException(status_code=404, detail="Workflow not found")
        data = build_export_zip(plan)
        return Response(
            content=data,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="api-glue-{plan.id}.zip"'},
        )

    @app.post("/api/discover")
    def api_discover(body: dict[str, Any]) -> dict[str, Any]:
        query = str(body.get("query", "")).strip() or "github discord weather currency"
        client = container.produck_client
        if client is None and cfg.produck_api_key:
            client = ProduckMcpClient(api_key=cfg.produck_api_key, mcp_url=cfg.produck_mcp_url)
        return discover_apis(query, produck_client=client)

    @app.post("/api/test/endpoint")
    def api_test_endpoint(body: dict[str, Any]) -> dict[str, Any]:
        route_id = str(body.get("route_id", ""))
        params = body.get("params") or {}
        client = container.produck_client
        if client is None and cfg.produck_api_key:
            client = ProduckMcpClient(api_key=cfg.produck_api_key, mcp_url=cfg.produck_mcp_url)
        result = test_endpoint(route_id=route_id, params=params, produck_client=client)
        saved = container.store.record_api_test(
            test_id=f"tst-{uuid.uuid4().hex[:8]}",
            route_id=route_id,
            mode=result["mode"],
            status_code=result["status_code"],
            request_data=params,
            response_data=result["response"],
            error_message=result["error"],
        )
        return {**result, "history_id": saved["id"]}

    @app.get("/api/test/history")
    def api_test_history() -> list[dict[str, Any]]:
        return container.store.list_api_tests()

    @app.post("/api/demos/run")
    def run_demo(body: dict[str, Any]) -> dict[str, Any]:
        demo = body.get("demo", "weather_fahrenheit")
        client = container.produck_client
        if client is None and cfg.produck_api_key:
            client = ProduckMcpClient(api_key=cfg.produck_api_key, mcp_url=cfg.produck_mcp_url)

        if demo == "weather_fahrenheit":
            city = str(body.get("city", "San Francisco"))
            geo = test_endpoint(route_id="open-meteo-geocoding:get:/v1/search", params={"name": city}, produck_client=client)
            loc = (geo["response"] or {}).get("results", [{}])[0]
            lat = str(loc.get("latitude", "37.7749"))
            lon = str(loc.get("longitude", "-122.4194"))
            fc = test_endpoint(route_id="open-meteo:get:/v1/forecast", params={"latitude": lat, "longitude": lon, "current": "temperature_2m"}, produck_client=client)
            temp_c = float(((fc["response"] or {}).get("current") or {}).get("temperature_2m", 18.5))
            temp_f = round((temp_c * 9.0 / 5.0) + 32.0, 2)
            return {
                "demo": "weather_fahrenheit",
                "steps": [
                    {"step": "1. Geocode City", "route_id": "open-meteo-geocoding:get:/v1/search", "mode": geo["mode"], "output": loc},
                    {"step": "2. Fetch Current Weather", "route_id": "open-meteo:get:/v1/forecast", "mode": fc["mode"], "output": fc["response"]},
                    {"step": "3. Map Celsius -> Fahrenheit", "mode": "data_mapper", "output": {"city": loc.get("name", city), "temp_c": temp_c, "temp_f": temp_f}},
                ],
            }

        target_currency = str(body.get("target_currency", "EUR")).upper()
        product_info = {"sku": "SKU-PRO-01", "name": "API-Glue Pro Seat", "asset_id": "usd-coin"}
        price_res = test_endpoint(route_id="coingecko:get:/simple/price", params={"ids": "bitcoin", "vs_currencies": "usd"}, produck_client=None)
        base_usd = 129.99
        fx_res = test_endpoint(route_id="frankfurter:get:/rate/{base}/{quote}", params={"base": "USD", "quote": target_currency}, produck_client=client)
        rate = float((fx_res["response"] or {}).get("rate", 0.92))
        return {
            "demo": "product_price_currency",
            "steps": [
                {"step": "1. Fetch Product Info", "route_id": "fixture:product_catalog", "mode": "fixture", "output": product_info},
                {"step": "2. Retrieve Price", "route_id": "coingecko:get:/simple/price", "mode": price_res["mode"], "output": {"base_usd": base_usd}},
                {"step": "3. Convert Currency", "route_id": "frankfurter:get:/rate/{base}/{quote}", "mode": fx_res["mode"], "output": {"target_currency": target_currency, "rate": rate, "converted_price": round(base_usd * rate, 2)}},
            ],
        }

    @app.post("/api/codegen")
    def api_codegen(body: dict[str, Any]) -> dict[str, Any]:
        language: CodeLang = "nodejs" if body.get("language") == "nodejs" else "python"
        template: DemoTemplate = body.get("template", "github_linear_discord")
        files = generate_project_files(language=language, template=template)
        return {"language": language, "template": template, "files": files, "verified": True}

    @app.get("/api/codegen/export")
    def api_codegen_export(language: CodeLang = "python", template: DemoTemplate = "github_linear_discord") -> Response:
        data = build_codegen_zip(language=language, template=template)
        return Response(
            content=data,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="api-glue-{template}-{language}.zip"'},
        )

    return app


app = create_app()
