"""CLI entry point to initialize or upgrade the SQLite database."""

from __future__ import annotations

from api_glue.config import get_settings
from api_glue.storage.db import init_db


def main() -> int:
    settings = get_settings()
    init_db(settings.database_path)
    print(f"Database ready: {settings.database_path} (mode={settings.app_mode.value})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
