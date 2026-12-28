"""Document retirement, reactivation, and purge."""

from __future__ import annotations

from typing import Any

from knowledge_hub.config import Settings
from knowledge_hub.db import connection, execute, fetch_one
from knowledge_hub.ingestion import IngestionError
from knowledge_hub.versions import VersionError, lock_source, reactivate_selected, retire_versions


def retire_source(settings: Settings, source_id: str, *, confirm: bool) -> None:
    if not confirm:
        raise IngestionError("Retiring a source requires --confirm")
    with connection(settings.ingest_dsn, settings) as conn:
        lock_source(conn, source_id)
        source = fetch_one(conn, "SELECT source_id, status FROM sources WHERE source_id = %s", (source_id,))
        if not source:
            raise IngestionError("Resource not found")
        if source["status"] == "retired":
            raise IngestionError("Source is already retired")
        try:
            retire_versions(conn, source_id)
        except VersionError as exc:
            raise IngestionError(str(exc)) from exc


def reactivate_source(settings: Settings, source_id: str, *, confirm: bool) -> None:
    if not confirm:
        raise IngestionError("Reactivating a source requires --confirm")
    with connection(settings.ingest_dsn, settings) as conn:
        lock_source(conn, source_id)
        source = fetch_one(conn, "SELECT source_id, status FROM sources WHERE source_id = %s", (source_id,))
        if not source:
            raise IngestionError("Resource not found")
        if source["status"] != "retired":
            raise IngestionError("Only a retired source can be reactivated")
        try:
            reactivate_selected(conn, source_id)
        except VersionError as exc:
            raise IngestionError(str(exc)) from exc


def purge_source(settings: Settings, source_id: str, *, confirm: bool) -> dict[str, Any]:
    if not confirm:
        raise IngestionError("Purging a source requires --confirm")
    with connection(settings.ingest_dsn, settings) as conn:
        lock_source(conn, source_id)
        source = fetch_one(conn, "SELECT source_id FROM sources WHERE source_id = %s", (source_id,))
        if not source:
            raise IngestionError("Resource not found")
        execute(conn, "DELETE FROM collection_sources WHERE source_id = %s", (source_id,))
        execute(conn, "DELETE FROM source_tags WHERE source_id = %s", (source_id,))
        execute(conn, "DELETE FROM source_domains WHERE source_id = %s", (source_id,))
        execute(conn, "DELETE FROM passages WHERE source_id = %s", (source_id,))
        execute(
            conn,
            """
            DELETE FROM sections
            WHERE document_id IN (
                SELECT d.document_id
                FROM documents d
                JOIN source_versions v ON v.source_version_id = d.source_version_id
                WHERE v.source_id = %s
            )
            """,
            (source_id,),
        )
        execute(
            conn,
            """
            DELETE FROM documents
            WHERE source_version_id IN (
                SELECT source_version_id FROM source_versions WHERE source_id = %s
            )
            """,
            (source_id,),
        )
        execute(conn, "DELETE FROM web_snapshots WHERE source_id = %s", (source_id,))
        execute(conn, "DELETE FROM source_versions WHERE source_id = %s", (source_id,))
        execute(conn, "DELETE FROM sources WHERE source_id = %s", (source_id,))
    return {
        "purged": source_id,
        "original_files_deleted": False,
        "limitations": [
            "Live rows were removed. Backups, snapshots, and WAL archives are not erased by this operation.",
            "The original source file was not deleted.",
        ],
    }
