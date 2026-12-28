"""Apply versioned SQL migrations from packaged resources."""

from __future__ import annotations

import re
from typing import Any

from knowledge_hub.config import Settings
from knowledge_hub.db import connection, fetch_all
from knowledge_hub.resources import ResourceError, migrations_dir, read_text
from knowledge_hub.versions import RECOVERY

MIGRATION_RE = re.compile(r"^(\d+)_.*\.sql$")
REVIEWED_MIGRATIONS = {
    "001_schema.sql",
    "002_privileges.sql",
    "003_admin_reads.sql",
    "004_collections_policy.sql",
    "005_privileges.sql",
    "006_release_hardening.sql",
    "007_version_lifecycle.sql",
}


class MigrationError(RuntimeError):
    """Raised when a migration cannot proceed safely."""


def migration_files() -> list[tuple[int, str, str]]:
    try:
        directory = migrations_dir()
    except ResourceError as exc:
        raise RuntimeError(str(exc)) from exc
    found: list[tuple[int, str, str]] = []
    unexpected: list[str] = []
    for item in directory.iterdir():
        name = item.name
        if name in REVIEWED_MIGRATIONS and item.is_file():
            match = MIGRATION_RE.match(name)
            if match:
                found.append((int(match.group(1)), name, read_text(item)))
            continue
        if item.is_file() and name.endswith(".sql"):
            unexpected.append(name)
    if unexpected:
        raise RuntimeError("Unexpected packaged SQL migrations are present")
    found.sort(key=lambda row: row[0])
    missing = sorted(REVIEWED_MIGRATIONS - {name for _version, name, _sql in found})
    if missing or not found:
        raise RuntimeError("No packaged SQL migrations were found")
    return found


def applied_versions(settings: Settings, dsn: str | None = None) -> set[int]:
    with connection(dsn or settings.retrieve_dsn, settings) as conn:
        exists = fetch_all(
            conn,
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = 'schema_migrations'
            """,
        )
        if not exists:
            return set()
        rows = fetch_all(conn, "SELECT version FROM schema_migrations")
        return {int(row["version"]) for row in rows}


def _table_exists(conn: Any, name: str) -> bool:
    rows = fetch_all(
        conn,
        """
        SELECT 1
        FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = %s
        """,
        (name,),
    )
    return bool(rows)


def _duplicate_current_sources(conn: Any) -> list[str]:
    if not _table_exists(conn, "source_versions"):
        return []
    rows = fetch_all(
        conn,
        """
        SELECT source_id
        FROM source_versions
        WHERE is_current
        GROUP BY source_id
        HAVING count(*) > 1
        ORDER BY source_id
        """,
    )
    return [str(row["source_id"]) for row in rows]


def _preflight_unique_current(conn: Any) -> None:
    duplicates = _duplicate_current_sources(conn)
    if duplicates:
        raise MigrationError(
            "Cannot determine a unique current version for source "
            + ", ".join(duplicates)
            + ". "
            + RECOVERY
        )


def _repair_unambiguous_indexed(conn: Any) -> None:
    if not _table_exists(conn, "source_versions"):
        return
    rows = fetch_all(
        conn,
        """
        SELECT s.source_id,
               count(*) FILTER (WHERE v.is_current) AS current_count,
               count(*) FILTER (WHERE v.status = 'indexed') AS indexed_count,
               count(*) FILTER (WHERE v.is_current AND v.status = 'indexed') AS current_indexed
        FROM sources s
        JOIN source_versions v ON v.source_id = s.source_id
        GROUP BY s.source_id
        """,
    )
    for row in rows:
        current_count = int(row["current_count"] or 0)
        indexed_count = int(row["indexed_count"] or 0)
        current_indexed = int(row["current_indexed"] or 0)
        if current_count == 1 and indexed_count > 1 and current_indexed == 1:
            conn.execute(
                """
                UPDATE source_versions
                SET status = 'historical', is_current = FALSE
                WHERE source_id = %s
                  AND status = 'indexed'
                  AND is_current IS NOT TRUE
                """,
                (row["source_id"],),
            )


def migrate(settings: Settings, *, through: int | None = None) -> list[int]:
    applied: list[int] = []
    current = applied_versions(settings, settings.migrator_dsn)
    with connection(settings.migrator_dsn, settings) as conn:
        for version, _name, sql in migration_files():
            if through is not None and version > through:
                continue
            if version in current:
                continue
            if version >= 6:
                _preflight_unique_current(conn)
            if version == 7:
                _repair_unambiguous_indexed(conn)
                _preflight_unique_current(conn)
            conn.execute(sql)
            applied.append(version)
    return applied


def migration_status(settings: Settings) -> dict[str, object]:
    expected = [version for version, _name, _sql in migration_files()]
    current = sorted(applied_versions(settings, settings.retrieve_dsn))
    pending = [version for version in expected if version not in set(current)]
    return {
        "expected": expected,
        "applied": current,
        "pending": pending,
        "current": current[-1] if current else None,
    }


def runtime_resources_available() -> dict[str, Any]:
    files = migration_files()
    return {
        "migrations": [name for _version, name, _sql in files],
        "count": len(files),
    }
