"""Database initialization, migration, and idempotent startup tests."""

from __future__ import annotations

from pathlib import Path

from api_glue.storage.db import init_db, reader, transaction, utc_now


def test_init_db_is_idempotent_and_preserves_existing_state(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "state.sqlite3"
    init_db(db_path)
    init_db(db_path)

    with reader(db_path) as conn:
        migrations = [row["version"] for row in conn.execute("SELECT version FROM schema_migrations")]
        assert migrations == [1, 2, 3]
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert journal_mode.lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    with transaction(db_path) as conn:
        conn.execute(
            "INSERT INTO integrations(id, name, enabled, created_at) VALUES (?, ?, 0, ?)",
            ("integration-1", "Existing workflow", utc_now()),
        )

    # Starting the application again must not reset tables or delete existing rows.
    init_db(db_path)
    with reader(db_path) as conn:
        rows = list(conn.execute("SELECT id, name FROM integrations"))
        assert [(row["id"], row["name"]) for row in rows] == [("integration-1", "Existing workflow")]
        assert [row["version"] for row in conn.execute("SELECT version FROM schema_migrations")] == [1, 2, 3]
