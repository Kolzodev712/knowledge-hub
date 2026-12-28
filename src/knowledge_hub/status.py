"""Consumer-safe and administrative status reports."""

from __future__ import annotations

from typing import Any

from knowledge_hub.access import (
    ClientProfile,
    access_sql,
    authorized_collections,
    requires_current_edition,
    resolve_client,
)
from knowledge_hub.config import Settings
from knowledge_hub.db import DatabaseError, connection, fetch_all, fetch_one
from knowledge_hub.migrate import migration_status


def knowledge_status(
    settings: Settings,
    *,
    include_admin: bool = False,
    client: ClientProfile | None = None,
    operator: bool = False,
) -> dict[str, Any]:
    profile = client or resolve_client(settings, operator=operator or include_admin)
    report: dict[str, Any] = {
        "service": "knowledge-hub",
        "availability": "unavailable",
        "retrieval_modes": ["lexical", "identifier"],
        "semantic_retrieval": "not_implemented",
        "collections": [],
        "limitations": [
            "Full-text retrieval is the supported search mode.",
            "Semantic retrieval is deferred.",
            "Live Cursor integration is unverified by this status report.",
        ],
    }
    try:
        with connection(settings.retrieve_dsn, settings) as conn:
            if profile.is_operator:
                collections = fetch_all(conn, "SELECT collection_id FROM collections ORDER BY collection_id")
                indexed = fetch_one(conn, "SELECT count(*) AS n FROM sources WHERE status = 'indexed'")
                registered = fetch_one(conn, "SELECT count(*) AS n FROM sources")
                passages = fetch_one(
                    conn,
                    """
                    SELECT count(*) AS n
                    FROM passages p
                    JOIN source_versions v ON v.source_version_id = p.source_version_id
                    WHERE v.status IN ('indexed', 'historical')
                    """,
                )
            else:
                allowed = authorized_collections(profile) or []
                if not allowed:
                    collections, indexed, registered, passages = [], {"n": 0}, {"n": 0}, {"n": 0}
                else:
                    collections = fetch_all(
                        conn,
                        """
                        SELECT collection_id FROM collections
                        WHERE collection_id = ANY(%s)
                        ORDER BY collection_id
                        """,
                        (allowed,),
                    )
                    params: dict[str, Any] = {}
                    visibility = access_sql(profile, params)
                    indexed = fetch_one(
                        conn,
                        f"SELECT count(DISTINCT s.source_id) AS n FROM sources s WHERE {visibility}",
                        params,
                    )
                    registered = indexed
                    version_clause = (
                        "v.status = 'indexed' AND v.is_current IS TRUE"
                        if requires_current_edition(profile)
                        else "v.status IN ('indexed', 'historical')"
                    )
                    passages = fetch_one(
                        conn,
                        f"""
                        SELECT count(DISTINCT p.passage_id) AS n
                        FROM passages p
                        JOIN sources s ON s.source_id = p.source_id
                        JOIN source_versions v ON v.source_version_id = p.source_version_id
                        WHERE {visibility}
                          AND {version_clause}
                        """,
                        params,
                    )
            report.update(
                {
                    "availability": "available",
                    "collections": [row["collection_id"] for row in collections],
                    "registered_sources": int(registered["n"]) if registered else 0,
                    "indexed_sources": int(indexed["n"]) if indexed else 0,
                    "passage_count": int(passages["n"]) if passages else 0,
                }
            )
            if include_admin:
                versions = fetch_one(conn, "SELECT count(*) AS n FROM source_versions")
                failed = fetch_one(
                    conn,
                    "SELECT count(*) AS n FROM ingestion_runs WHERE status IN ('failed', 'partial')",
                )
                report["source_versions"] = int(versions["n"]) if versions else 0
                report["failed_ingestion_runs"] = int(failed["n"]) if failed else 0
                report["migrations"] = migration_status(settings)
    except DatabaseError:
        report["limitations"].append("Database connection failed.")
    return report
