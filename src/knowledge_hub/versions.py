"""Atomic source-version transitions shared by ingestion and lifecycle operations."""

from __future__ import annotations

from typing import Any

from knowledge_hub.db import execute, fetch_all, fetch_one

RECOVERY = (
    "The intended current version cannot be determined. "
    "Do not delete the database or rewrite applied migrations. "
    "Inspect source_versions for this source, restore a known-good backup if needed, "
    "then re-run knowledge-hub migrate."
)


class VersionError(RuntimeError):
    """Raised when a version transition cannot proceed safely."""


def lock_source(conn: Any, source_id: str) -> None:
    execute(conn, "SELECT pg_advisory_xact_lock(hashtext(%s))", (source_id,))


def current_versions(conn: Any, source_id: str) -> list[dict[str, Any]]:
    return fetch_all(
        conn,
        """
        SELECT source_version_id, status, is_current, content_sha256, extraction_version, index_version
        FROM source_versions
        WHERE source_id = %s AND is_current
        """,
        (source_id,),
    )


def assert_single_current(conn: Any, source_id: str, *, required: bool = True) -> dict[str, Any] | None:
    rows = current_versions(conn, source_id)
    if len(rows) > 1:
        raise VersionError(RECOVERY)
    if required and not rows:
        raise VersionError(RECOVERY)
    return rows[0] if rows else None


def promote_current(conn: Any, source_id: str, version_id: str) -> None:
    """Make one valid version current and mark other valid versions historical."""
    target = fetch_one(
        conn,
        """
        SELECT source_version_id, status
        FROM source_versions
        WHERE source_id = %s AND source_version_id = %s
        """,
        (source_id, version_id),
    )
    if not target:
        raise VersionError("Resource not found")
    execute(conn, "UPDATE source_versions SET is_current = FALSE WHERE source_id = %s", (source_id,))
    execute(
        conn,
        """
        UPDATE source_versions
        SET status = 'historical', is_current = FALSE
        WHERE source_id = %s
          AND source_version_id <> %s
          AND status IN ('indexed', 'historical', 'staging')
        """,
        (source_id, version_id),
    )
    execute(
        conn,
        """
        UPDATE source_versions
        SET status = 'indexed', is_current = TRUE, ingested_at = COALESCE(ingested_at, now())
        WHERE source_version_id = %s
        """,
        (version_id,),
    )
    execute(
        conn,
        "UPDATE sources SET status = 'indexed', updated_at = now() WHERE source_id = %s",
        (source_id,),
    )
    indexed = fetch_all(
        conn,
        "SELECT source_version_id FROM source_versions WHERE source_id = %s AND status = 'indexed'",
        (source_id,),
    )
    current = current_versions(conn, source_id)
    if len(indexed) != 1 or len(current) != 1 or current[0]["source_version_id"] != version_id:
        raise VersionError("Version transition produced an inconsistent current edition")


def retire_versions(conn: Any, source_id: str) -> str:
    current = assert_single_current(conn, source_id, required=False)
    if current is None:
        indexed = fetch_all(
            conn,
            """
            SELECT source_version_id
            FROM source_versions
            WHERE source_id = %s AND status = 'indexed'
            """,
            (source_id,),
        )
        if len(indexed) != 1:
            raise VersionError(RECOVERY)
        current_id = indexed[0]["source_version_id"]
    else:
        current_id = current["source_version_id"]
    execute(
        conn,
        """
        UPDATE source_versions
        SET status = 'retired', is_current = FALSE
        WHERE source_id = %s AND source_version_id <> %s AND status IN ('indexed', 'historical', 'staging', 'retired')
        """,
        (source_id, current_id),
    )
    execute(
        conn,
        """
        UPDATE source_versions
        SET status = 'retired', is_current = TRUE
        WHERE source_id = %s AND source_version_id = %s
        """,
        (source_id, current_id),
    )
    execute(conn, "UPDATE sources SET status = 'retired', updated_at = now() WHERE source_id = %s", (source_id,))
    return current_id


def reactivate_selected(conn: Any, source_id: str) -> str:
    selected = fetch_all(
        conn,
        """
        SELECT source_version_id
        FROM source_versions
        WHERE source_id = %s
          AND is_current
          AND status = 'retired'
          AND EXISTS (
              SELECT 1 FROM passages p WHERE p.source_version_id = source_versions.source_version_id
          )
        """,
        (source_id,),
    )
    if len(selected) != 1:
        raise VersionError(
            "No uniquely selected retired edition is available to reactivate. " + RECOVERY
        )
    version_id = selected[0]["source_version_id"]
    execute(
        conn,
        """
        UPDATE source_versions
        SET status = 'historical', is_current = FALSE
        WHERE source_id = %s AND status = 'retired' AND source_version_id <> %s
        """,
        (source_id, version_id),
    )
    promote_current(conn, source_id, version_id)
    return version_id


def invalidate_external_disclosure(conn: Any, source_id: str) -> None:
    execute(
        conn,
        """
        UPDATE sources
        SET external_disclosure_permitted = FALSE,
            disclosure_policy = CASE
                WHEN disclosure_policy = 'APPROVED_REMOTE_CONTEXT' THEN 'LOCAL_ONLY'
                ELSE disclosure_policy
            END,
            updated_at = now()
        WHERE source_id = %s
        """,
        (source_id,),
    )
