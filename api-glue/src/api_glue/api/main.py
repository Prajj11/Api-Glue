"""FastAPI application: private operator control routes and public signed webhook ingress."""

from __future__ import annotations

import asyncio
import hmac
import logging
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as StarletteHTTPException

from api_glue.config import Settings, get_settings
from api_glue.core import agent_codegen, service
from api_glue.core.ingest import ingest_github_delivery
from api_glue.core.service import ServiceError
from api_glue.storage.db import init_db
from api_glue.worker import RunWorker

logger = logging.getLogger("api_glue.api")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PromptRequest(StrictModel):
    prompt: str
    criteria: list[str] | None = None


class PreviewRequest(StrictModel):
    title: str
    body: str = ""


class ActivateRequest(StrictModel):
    plan_hash: str
    workspace: str
    actor: str


class ActorRequest(StrictModel):
    actor: str


class DecisionRequest(StrictModel):
    decision: str
    actor: str
    version: int
    criterion: str | None = None


class RepairRequest(StrictModel):
    actor: str | None = None


class ResumeRequest(StrictModel):
    actor: str
    patch_hash: str | None = None
    version: int | None = None


class ReconcileRequest(StrictModel):
    candidate_id: str
    actor: str
    version: int | None = None


class DemoDeliverRequest(StrictModel):
    scenario: str
    delivery_id: str | None = None
    fault: str | None = None


class ProduckSearchRequest(StrictModel):
    query: str
    provider: str | None = None
    limit: int = 5


class ProduckExecuteRequest(StrictModel):
    route_id: str
    path_params: dict[str, Any] | None = None
    query_params: dict[str, Any] | None = None


class ProduckChainRequest(StrictModel):
    city: str = "Bengaluru"
    base: str = "USD"
    quote: str = "INR"


class AgentGenerateRequest(StrictModel):
    prompt: str
    max_apis: int = 3


def _error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    suggested_action: str,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    correlation_id = getattr(request.state, "correlation_id", "unknown")
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "suggested_action": suggested_action,
        "correlation_id": correlation_id,
    }
    if extra:
        error.update(extra)
    return JSONResponse(status_code=status_code, content={"error": error})


def _operator_auth(request: Request) -> None:
    # Fixture deployments are intentionally open for demos. Live deployments
    # still require the configured operator token.
    if getattr(request.app.state, "operator_auth_disabled", False):
        request.state.operator_actor = "fixture-demo"
        return
    expected = request.app.state.operator_token
    if not expected:
        raise ServiceError(
            "operator_auth_unavailable",
            "Operator authentication is not configured for this server.",
            status_code=503,
        )
    provided = ""
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        provided = auth_header[7:].strip()
    if not provided:
        provided = (request.headers.get("x-operator-token") or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise ServiceError(
            "unauthorized",
            "A valid operator credential is required for control routes.",
            status_code=401,
            suggested_action="Provide Authorization: Bearer <operator token>; use the local fixture bootstrap or live OPERATOR_TOKEN.",
        )
    request.state.operator_actor = "operator"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the API app with explicit settings and optional embedded worker."""
    resolved = settings or get_settings()
    if resolved.is_live and not (resolved.operator_token and resolved.operator_token.get_secret_value()):
        raise RuntimeError("Live mode requires an explicit OPERATOR_TOKEN environment variable.")
    init_db(resolved.database_path)
    explicit_operator_token = bool(
        resolved.operator_token and resolved.operator_token.get_secret_value()
    )
    if explicit_operator_token:
        assert resolved.operator_token is not None
        operator_token = resolved.operator_token.get_secret_value()
    else:
        operator_token = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        init_db(resolved.database_path)
        worker_task: asyncio.Task[None] | None = None
        stop_event = asyncio.Event()
        if resolved.embedded_worker:
            worker = RunWorker(resolved)

            async def _worker_loop() -> None:
                while not stop_event.is_set():
                    try:
                        processed = await asyncio.to_thread(worker.run_once)
                    except Exception:  # pragma: no cover - defensive background logging
                        logger.exception("Embedded worker iteration failed")
                        processed = False
                    if not processed:
                        try:
                            await asyncio.wait_for(
                                stop_event.wait(), timeout=resolved.worker_poll_seconds
                            )
                        except TimeoutError:
                            pass

            worker_task = asyncio.create_task(_worker_loop())
        try:
            yield
        finally:
            stop_event.set()
            if worker_task is not None:
                worker_task.cancel()
                try:
                    await worker_task
                except (asyncio.CancelledError, Exception):
                    pass

    app = FastAPI(
        title="API-Glue",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/openapi.json",
    )
    app.state.settings = resolved
    app.state.operator_token = operator_token
    app.state.explicit_operator_token = explicit_operator_token
    app.state.operator_auth_disabled = resolved.is_fixture

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-ID", "X-Operator-Token"],
        expose_headers=["X-Correlation-ID"],
    )

    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next: Any) -> Any:
        correlation_id = request.headers.get("x-correlation-id") or secrets.token_hex(12)
        request.state.correlation_id = correlation_id
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["X-Response-Time-Ms"] = str(int((time.perf_counter() - started) * 1000))
        return response

    @app.exception_handler(ServiceError)
    async def service_error_handler(request: Request, exc: ServiceError) -> JSONResponse:
        return _error_response(
            request,
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            suggested_action=exc.suggested_action,
            extra=exc.to_dict()
            | {"code": exc.code, "message": exc.message, "suggested_action": exc.suggested_action},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = []
        for item in exc.errors():
            errors.append(
                {
                    "location": ".".join(str(part) for part in item.get("loc", [])),
                    "message": str(item.get("msg", "Invalid value")),
                    "type": str(item.get("type", "value_error")),
                }
            )
        return _error_response(
            request,
            status_code=422,
            code="invalid_request",
            message="Request body or parameters failed validation.",
            suggested_action="Correct the highlighted fields and retry.",
            extra={"fields": errors},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code == 404 else "http_error"
        return _error_response(
            request,
            status_code=exc.status_code,
            code=code,
            message=str(exc.detail) if exc.detail else "Request failed.",
            suggested_action="Check the route and method.",
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled API error (correlation_id=%s)", request.state.correlation_id)
        return _error_response(
            request,
            status_code=500,
            code="internal_error",
            message="The server could not complete the request. No partial operator action was reported as successful.",
            suggested_action="Inspect local server logs using the correlation ID and retry safely with a fresh read.",
        )

    # ------------------------------------------------------------- public
    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "api-glue",
            "mode": resolved.app_mode.value,
            "workspace": service.workspace_name(resolved),
        }

    @app.post("/api/session/local")
    def local_session(request: Request) -> dict[str, Any]:
        if not resolved.is_fixture:
            raise ServiceError(
                "fixture_only",
                "Local session bootstrap is available only in the isolated fixture workspace.",
                status_code=403,
                suggested_action="Enter the live OPERATOR_TOKEN in the operator console.",
            )
        if app.state.explicit_operator_token:
            raise ServiceError(
                "local_bootstrap_disabled",
                "An explicit OPERATOR_TOKEN is configured; local bootstrap is disabled.",
                status_code=403,
                suggested_action="Enter the configured operator token in the operator console.",
            )
        client_host = request.client.host if request.client else ""
        if client_host not in LOOPBACK_HOSTS:
            raise ServiceError(
                "loopback_required",
                "Local fixture bootstrap is restricted to loopback clients.",
                status_code=403,
                suggested_action="Run the operator console and API on the same local machine.",
            )
        return {
            "token": app.state.operator_token,
            "mode": resolved.app_mode.value,
            "workspace": service.workspace_name(resolved),
            "expires": "server_process",
        }

    @app.post("/hooks/github")
    async def github_hook(request: Request) -> JSONResponse:
        raw_body = await request.body()
        status_code, payload = await asyncio.to_thread(
            ingest_github_delivery,
            resolved.database_path,
            resolved,
            raw_body=raw_body,
            headers=dict(request.headers),
        )
        return JSONResponse(status_code=status_code, content=payload)

    # ---------------------------------------------------------- operator
    auth = Depends(_operator_auth)

    @app.get("/api/capabilities", dependencies=[auth])
    def get_capabilities() -> dict[str, Any]:
        return service.capabilities(resolved)

    @app.post("/api/connections/check", dependencies=[auth])
    def check_connections() -> dict[str, Any]:
        return service.check_connections(resolved)

    @app.post("/api/produck/live-probe", dependencies=[auth])
    def probe_produck_live() -> dict[str, Any]:
        return service.probe_produck_live(resolved)

    @app.post("/api/produck/search", dependencies=[auth])
    def search_produck(body: ProduckSearchRequest) -> dict[str, Any]:
        return service.produck_search(
            resolved, query=body.query, provider=body.provider, limit=body.limit
        )

    @app.post("/api/produck/execute", dependencies=[auth])
    def execute_produck(body: ProduckExecuteRequest) -> dict[str, Any]:
        return service.produck_execute_public_route(
            resolved,
            route_id=body.route_id,
            path_params=body.path_params,
            query_params=body.query_params,
        )

    @app.post("/api/produck/chain-demo", dependencies=[auth])
    def run_produck_chain(body: ProduckChainRequest) -> dict[str, Any]:
        return service.produck_run_chain_demo(
            resolved, city=body.city, base=body.base, quote=body.quote
        )

    @app.post("/api/agent/generate", dependencies=[auth])
    def generate_integration_code(body: AgentGenerateRequest) -> dict[str, Any]:
        return agent_codegen.run_integration_agent(
            resolved, prompt=body.prompt, max_apis=body.max_apis
        )

    @app.post("/api/plans", status_code=201, dependencies=[auth])
    def create_plan(body: PromptRequest) -> dict[str, Any]:
        return service.create_plan(resolved, body.prompt, criteria=body.criteria)

    @app.get("/api/plans/{plan_id}", dependencies=[auth])
    def get_plan(plan_id: str) -> dict[str, Any]:
        return service.get_plan(resolved, plan_id)

    @app.post("/api/plans/{plan_id}/preview", dependencies=[auth])
    def preview_plan(plan_id: str, body: PreviewRequest) -> dict[str, Any]:
        return service.preview_plan(resolved, plan_id, title=body.title, body=body.body)

    @app.post("/api/plans/{plan_id}/activate", dependencies=[auth])
    def activate_plan(plan_id: str, body: ActivateRequest) -> dict[str, Any]:
        return service.activate_plan(
            resolved,
            plan_id,
            plan_hash=body.plan_hash,
            workspace=body.workspace,
            actor=body.actor,
        )

    @app.get("/api/plans/{plan_id}/export", dependencies=[auth])
    def export_plan(plan_id: str) -> StreamingResponse:
        from api_glue.exporter.package import build_export_archive

        archive, filename = build_export_archive(resolved, plan_id)
        return StreamingResponse(
            iter([archive]),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Plan-Id": plan_id,
            },
        )

    @app.get("/api/integrations", dependencies=[auth])
    def list_integrations() -> dict[str, Any]:
        return service.list_integrations(resolved)

    @app.post("/api/integrations/{integration_id}/pause", dependencies=[auth])
    def pause_integration(integration_id: str, body: ActorRequest) -> dict[str, Any]:
        return service.pause_integration(resolved, integration_id, actor=body.actor)

    @app.post("/api/integrations/{integration_id}/resume", dependencies=[auth])
    def resume_integration(integration_id: str, body: ActorRequest) -> dict[str, Any]:
        return service.resume_integration(resolved, integration_id, actor=body.actor)

    @app.get("/api/runs", dependencies=[auth])
    def list_runs(
        state: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return service.list_runs(resolved, state=state, limit=limit, offset=offset)

    @app.get("/api/runs/{run_id}", dependencies=[auth])
    def get_run(run_id: str) -> dict[str, Any]:
        return service.get_run(resolved, run_id)

    @app.post("/api/runs/{run_id}/decision", dependencies=[auth])
    def decide_run(run_id: str, body: DecisionRequest) -> dict[str, Any]:
        return service.decide_review(
            resolved,
            run_id,
            decision=body.decision,
            actor=body.actor,
            version=body.version,
            criterion=body.criterion,
        )

    @app.post("/api/runs/{run_id}/repair", dependencies=[auth])
    def repair_run(run_id: str, body: RepairRequest | None = None) -> dict[str, Any]:
        del body
        return service.preview_repair(resolved, run_id)

    @app.post("/api/runs/{run_id}/resume", dependencies=[auth])
    def resume_run(run_id: str, body: ResumeRequest) -> dict[str, Any]:
        return service.resume_run(
            resolved,
            run_id,
            actor=body.actor,
            patch_hash=body.patch_hash,
            version=body.version,
        )

    @app.post("/api/runs/{run_id}/reconcile", dependencies=[auth])
    def reconcile_run(run_id: str, body: ReconcileRequest) -> dict[str, Any]:
        return service.reconcile_run(
            resolved,
            run_id,
            candidate_id=body.candidate_id,
            actor=body.actor,
            version=body.version,
        )

    @app.post("/api/demo/deliver", dependencies=[auth])
    def deliver_demo(body: DemoDeliverRequest) -> dict[str, Any]:
        return service.deliver_demo_event(
            resolved,
            scenario=body.scenario,
            delivery_id=body.delivery_id,
            fault=body.fault,
        )

    return app


app = create_app()
