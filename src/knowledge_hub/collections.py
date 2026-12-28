"""User-defined collections for organization and access control."""

from __future__ import annotations

import re
from typing import Any

from knowledge_hub.config import Settings
from knowledge_hub.db import connection, execute, fetch_all, fetch_one

COLLECTION_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")


class CollectionError(ValueError):
    """Raised when a collection operation is invalid."""


def _validate_id(collection_id: str) -> str:
    value = collection_id.strip()
    if not COLLECTION_ID_RE.match(value):
        raise CollectionError("collection_id must be a lowercase slug")
    return value


def create_collection(
    settings: Settings,
    collection_id: str,
    *,
    title: str | None = None,
    description: str = "",
    access_policy: str = "private",
) -> dict[str, Any]:
    collection_id = _validate_id(collection_id)
    if access_policy not in {"private", "shared", "restricted"}:
        raise CollectionError("access_policy must be private, shared, or restricted")
    with connection(settings.ingest_dsn, settings) as conn:
        existing = fetch_one(conn, "SELECT collection_id FROM collections WHERE collection_id = %s", (collection_id,))
        if existing:
            raise CollectionError(f"Collection already exists: {collection_id}")
        execute(
            conn,
            """
            INSERT INTO collections (collection_id, title, description, access_policy)
            VALUES (%s, %s, %s, %s)
            """,
            (collection_id, title or collection_id, description, access_policy),
        )
    return inspect_collection(settings, collection_id, dsn=settings.ingest_dsn)


def list_collections(
    settings: Settings,
    *,
    dsn: str | None = None,
    allowed: list[str] | None = None,
    local_inference: bool | None = None,
    external_model_disclosure: bool | None = None,
    permitted_disclosure: list[str] | None = None,
) -> list[dict[str, Any]]:
    clauses = ["TRUE"]
    params: list[Any] = []
    if allowed is not None:
        if not allowed:
            return []
        clauses.append("c.collection_id = ANY(%s)")
        params.append(allowed)
    visibility = "s.status = 'indexed'"
    extra: list[Any] = []
    if allowed is not None:
        visibility += " AND s.local_retrieval_permitted IS TRUE AND s.disclosure_policy <> 'RESTRICTED'"
        if external_model_disclosure or local_inference is False:
            visibility += (
                " AND s.disclosure_policy = 'APPROVED_REMOTE_CONTEXT'"
                " AND s.external_disclosure_permitted IS TRUE"
                " AND EXISTS (SELECT 1 FROM source_versions v WHERE v.source_id = s.source_id"
                " AND v.status = 'indexed' AND v.is_current IS TRUE)"
            )
        elif local_inference:
            visibility += " AND s.disclosure_policy IN ('LOCAL_ONLY', 'APPROVED_REMOTE_CONTEXT')"
        if permitted_disclosure:
            visibility += " AND s.disclosure_policy = ANY(%s)"
            extra.append(permitted_disclosure)
    sql = f"""
        SELECT c.*,
               count(DISTINCT cs.source_id) FILTER (
                   WHERE {visibility}
               ) AS source_count
        FROM collections c
        LEFT JOIN collection_sources cs ON cs.collection_id = c.collection_id
        LEFT JOIN sources s ON s.source_id = cs.source_id
        WHERE {' AND '.join(clauses)}
        GROUP BY c.collection_id
        ORDER BY c.collection_id
    """
    with connection(dsn or settings.retrieve_dsn, settings) as conn:
        return fetch_all(conn, sql, tuple(extra + params))


def inspect_collection(settings: Settings, collection_id: str, *, dsn: str | None = None) -> dict[str, Any]:
    collection_id = _validate_id(collection_id)
    with connection(dsn or settings.retrieve_dsn, settings) as conn:
        row = fetch_one(conn, "SELECT * FROM collections WHERE collection_id = %s", (collection_id,))
        if not row:
            raise CollectionError("Resource not found")
        sources = fetch_all(
            conn,
            """
            SELECT s.source_id, s.title, s.status
            FROM collection_sources cs
            JOIN sources s ON s.source_id = cs.source_id
            WHERE cs.collection_id = %s
            ORDER BY s.title
            """,
            (collection_id,),
        )
    row["sources"] = sources
    return row


def assign_source(settings: Settings, collection_id: str, source_id: str) -> None:
    collection_id = _validate_id(collection_id)
    with connection(settings.ingest_dsn, settings) as conn:
        collection = fetch_one(conn, "SELECT collection_id FROM collections WHERE collection_id = %s", (collection_id,))
        source = fetch_one(conn, "SELECT source_id FROM sources WHERE source_id = %s", (source_id,))
        if not collection or not source:
            raise CollectionError("Resource not found")
        execute(
            conn,
            """
            INSERT INTO collection_sources (collection_id, source_id)
            VALUES (%s, %s)
            ON CONFLICT DO NOTHING
            """,
            (collection_id, source_id),
        )


def remove_collection(settings: Settings, collection_id: str, *, confirm: bool) -> dict[str, Any]:
    if not confirm:
        raise CollectionError("Removing a collection requires --confirm")
    collection_id = _validate_id(collection_id)
    with connection(settings.ingest_dsn, settings) as conn:
        existing = fetch_one(conn, "SELECT collection_id FROM collections WHERE collection_id = %s", (collection_id,))
        if not existing:
            raise CollectionError("Resource not found")
        execute(conn, "DELETE FROM collection_sources WHERE collection_id = %s", (collection_id,))
        execute(conn, "DELETE FROM collections WHERE collection_id = %s", (collection_id,))
    return {"removed": collection_id, "documents_retained": True}


def source_collections(settings: Settings, source_id: str, *, dsn: str | None = None) -> list[str]:
    with connection(dsn or settings.retrieve_dsn, settings) as conn:
        rows = fetch_all(
            conn,
            "SELECT collection_id FROM collection_sources WHERE source_id = %s ORDER BY collection_id",
            (source_id,),
        )
    return [row["collection_id"] for row in rows]
