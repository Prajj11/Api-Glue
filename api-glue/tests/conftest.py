"""Shared test fixtures. Every test uses an isolated temporary SQLite database."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api_glue.api.main import create_app
from api_glue.config import Settings
from api_glue.core import service
from api_glue.storage.db import init_db
from api_glue.worker import RunWorker

PROMPT_BOTH = (
    "When someone opens a GitHub issue describing data loss or a complete outage, "
    "create a Linear issue for the Engineering team and post its link in the bugs "
    "channel on Discord. Send ambiguous reports to me for review."
)


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    db_path = tmp_path / "test.sqlite3"
    resolved = Settings(
        app_mode="fixture",
        database_path=db_path,
        enable_test_faults=True,
        embedded_worker=False,
        produck_execution_enabled=False,
        model_provider="fixture",
    )
    init_db(db_path)
    return resolved


@pytest.fixture()
def worker(settings: Settings) -> RunWorker:
    return RunWorker(settings)


@pytest.fixture()
def active_workflow(settings: Settings) -> dict[str, Any]:
    plan = service.create_plan(settings, PROMPT_BOTH)
    service.preview_plan(
        settings,
        plan["id"],
        title="Saving removes every line",
        body="Saving removes every line permanently.",
    )
    service.activate_plan(
        settings,
        plan["id"],
        plan_hash=plan["plan_hash"],
        workspace="fixture",
        actor="pytest",
    )
    return plan


@pytest.fixture()
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client
