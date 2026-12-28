"""Source registration and optional user-defined taxonomy."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from knowledge_hub.config import Settings, load_json
from knowledge_hub.db import connection, execute, fetch_all, fetch_one
from knowledge_hub.permissions import PermissionError, merge_omitted_metadata, normalize_permissions, strict_bool
from knowledge_hub.privacy import like_escape
from knowledge_hub.versions import lock_source

SOURCE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,80}$")
DEFAULT_DISCLOSURE = "LOCAL_ONLY"


class SourceError(ValueError):
    """Raised when a source cannot be registered or inspected."""


def load_domains(settings: Settings, dsn: str | None = None) -> int:
    if not settings.domains_path.is_file():
        return 0
    payload = load_json(settings.domains_path)
    domains = payload["domains"] if isinstance(payload, dict) else payload
    count = 0
    with connection(dsn or settings.ingest_dsn, settings) as conn:
        for item in domains:
            execute(
                conn,
                """
                INSERT INTO domains (domain_id, title, description)
                VALUES (%s, %s, %s)
                ON CONFLICT (domain_id) DO UPDATE
                SET title = EXCLUDED.title, description = EXCLUDED.description
                """,
                (item["id"], item["title"], item.get("description", "")),
            )
            count += 1
    return count


def register_source(settings: Settings, record: dict[str, Any], dsn: str | None = None) -> str:
    source_id = str(record["source_id"]).strip()
    if not SOURCE_ID_RE.match(source_id):
        raise SourceError("source_id must be a lowercase slug")
    record = dict(record)
    with connection(dsn or settings.ingest_dsn, settings) as conn:
        lock_source(conn, source_id)
        existing = fetch_one(conn, "SELECT * FROM sources WHERE source_id = %s", (source_id,))
        if existing:
            domain_rows = fetch_all(conn, "SELECT domain_id FROM source_domains WHERE source_id = %s", (source_id,))
            tag_rows = fetch_all(conn, "SELECT tag FROM source_tags WHERE source_id = %s", (source_id,))
            existing_view = dict(existing)
            existing_view["domains"] = [row["domain_id"] for row in domain_rows]
            existing_view["tags"] = [row["tag"] for row in tag_rows]
            record = merge_omitted_metadata(record, existing_view)
        try:
            record = normalize_permissions(record, defaults=existing is None)
            if existing is None:
                record = normalize_permissions(record, defaults=True)
        except PermissionError as exc:
            raise SourceError(str(exc)) from exc
        if "title" not in record or not record.get("title"):
            raise SourceError("title is required")
        domains = list(record.get("domains") or [])
        tags = list(record.get("tags") or [])
        disclosure = str(record.get("disclosure_policy") or DEFAULT_DISCLOSURE).upper()
        if disclosure not in {"LOCAL_ONLY", "APPROVED_REMOTE_CONTEXT", "RESTRICTED"}:
            raise SourceError("disclosure_policy is invalid")
        metadata = record.get("metadata_provenance") or {}
        # Registration never grants external disclosure. Only an explicit disclose command can.
        if existing:
            external = bool(existing.get("external_disclosure_permitted"))
            if external:
                disclosure = str(existing.get("disclosure_policy") or disclosure).upper()
            elif disclosure == "APPROVED_REMOTE_CONTEXT":
                disclosure = DEFAULT_DISCLOSURE
        else:
            external = False
            if disclosure == "APPROVED_REMOTE_CONTEXT":
                disclosure = DEFAULT_DISCLOSURE
        execute(
            conn,
            """
            INSERT INTO sources (
                source_id, title, authors, publisher, source_type, authority_type,
                disclosure_policy, status, canonical_url, known_limitations,
                rights_holder, license_id, license_url, source_origin, processing_basis,
                indexing_permitted, local_retrieval_permitted, external_disclosure_permitted,
                shared_retrieval_permitted, export_permitted, retention_notes,
                metadata_provenance, identity_key, updated_at
            )
            VALUES (
                %s, %s, %s::jsonb, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s,
                %s::jsonb, %s, now()
            )
            ON CONFLICT (source_id) DO UPDATE SET
                title = EXCLUDED.title,
                authors = EXCLUDED.authors,
                publisher = EXCLUDED.publisher,
                source_type = EXCLUDED.source_type,
                authority_type = EXCLUDED.authority_type,
                disclosure_policy = EXCLUDED.disclosure_policy,
                canonical_url = EXCLUDED.canonical_url,
                known_limitations = EXCLUDED.known_limitations,
                rights_holder = EXCLUDED.rights_holder,
                license_id = EXCLUDED.license_id,
                license_url = EXCLUDED.license_url,
                source_origin = EXCLUDED.source_origin,
                processing_basis = EXCLUDED.processing_basis,
                indexing_permitted = EXCLUDED.indexing_permitted,
                local_retrieval_permitted = EXCLUDED.local_retrieval_permitted,
                external_disclosure_permitted = EXCLUDED.external_disclosure_permitted,
                shared_retrieval_permitted = EXCLUDED.shared_retrieval_permitted,
                export_permitted = EXCLUDED.export_permitted,
                retention_notes = EXCLUDED.retention_notes,
                metadata_provenance = EXCLUDED.metadata_provenance,
                identity_key = COALESCE(EXCLUDED.identity_key, sources.identity_key),
                updated_at = now()
            """,
            (
                source_id,
                record["title"],
                json.dumps(record.get("authors") or []),
                record.get("publisher"),
                record.get("source_type", "document"),
                record.get("authority_type", "unspecified"),
                disclosure,
                record.get("status", "registered"),
                record.get("canonical_url"),
                record.get("known_limitations", ""),
                record.get("rights_holder"),
                record.get("license_id"),
                record.get("license_url"),
                record.get("source_origin"),
                record.get("processing_basis"),
                strict_bool(record.get("indexing_permitted", True), "indexing_permitted"),
                strict_bool(record.get("local_retrieval_permitted", True), "local_retrieval_permitted"),
                external,
                strict_bool(record.get("shared_retrieval_permitted", False), "shared_retrieval_permitted"),
                strict_bool(record.get("export_permitted", False), "export_permitted"),
                record.get("retention_notes", ""),
                json.dumps(metadata),
                record.get("identity_key"),
            ),
        )
        if existing and existing["status"] == "retired":
            execute(conn, "UPDATE sources SET status = 'retired' WHERE source_id = %s", (source_id,))
        execute(conn, "DELETE FROM source_domains WHERE source_id = %s", (source_id,))
        for domain_id in domains:
            exists = fetch_one(conn, "SELECT domain_id FROM domains WHERE domain_id = %s", (domain_id,))
            if not exists:
                raise SourceError(f"Unknown domain: {domain_id}")
            execute(
                conn,
                "INSERT INTO source_domains (source_id, domain_id) VALUES (%s, %s)",
                (source_id, domain_id),
            )
        execute(conn, "DELETE FROM source_tags WHERE source_id = %s", (source_id,))
        for tag in tags:
            execute(conn, "INSERT INTO source_tags (source_id, tag) VALUES (%s, %s)", (source_id, str(tag)))
    return source_id


def load_catalog(settings: Settings, path: Path | None = None, dsn: str | None = None) -> int:
    catalog_path = path or settings.catalog_path
    if catalog_path is None or not catalog_path.is_file():
        raise SourceError("No catalog path is configured")
    payload = load_json(catalog_path)
    sources = payload["sources"] if isinstance(payload, dict) else payload
    load_domains(settings, dsn=dsn)
    count = 0
    for record in sources:
        register_source(settings, record, dsn=dsn)
        count += 1
    return count


def list_sources(
    settings: Settings,
    *,
    dsn: str | None = None,
    domain: str | None = None,
    source_type: str | None = None,
    authority_type: str | None = None,
    status: str | None = None,
    author: str | None = None,
    collection: str | None = None,
    tag: str | None = None,
    allowed_collections: list[str] | None = None,
    local_inference: bool | None = None,
    external_model_disclosure: bool | None = None,
    permitted_disclosure: list[str] | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[dict[str, Any]]:
    clauses = ["TRUE"]
    params: list[Any] = []
    if domain:
        clauses.append("EXISTS (SELECT 1 FROM source_domains sd WHERE sd.source_id = s.source_id AND sd.domain_id = %s)")
        params.append(domain)
    if tag:
        clauses.append("EXISTS (SELECT 1 FROM source_tags st WHERE st.source_id = s.source_id AND st.tag = %s)")
        params.append(tag)
    if collection:
        clauses.append(
            "EXISTS (SELECT 1 FROM collection_sources cs WHERE cs.source_id = s.source_id AND cs.collection_id = %s)"
        )
        params.append(collection)
    if allowed_collections is not None:
        if not allowed_collections:
            return []
        clauses.append(
            "EXISTS (SELECT 1 FROM collection_sources cs WHERE cs.source_id = s.source_id AND cs.collection_id = ANY(%s))"
        )
        params.append(allowed_collections)
        clauses.append("s.status = 'indexed'")
        clauses.append("s.disclosure_policy <> 'RESTRICTED'")
        clauses.append("s.local_retrieval_permitted IS TRUE")
        if external_model_disclosure or local_inference is False:
            clauses.append("s.disclosure_policy = 'APPROVED_REMOTE_CONTEXT'")
            clauses.append("s.external_disclosure_permitted IS TRUE")
            clauses.append(
                "EXISTS (SELECT 1 FROM source_versions v WHERE v.source_id = s.source_id"
                " AND v.status = 'indexed' AND v.is_current IS TRUE)"
            )
        elif local_inference:
            clauses.append("s.disclosure_policy IN ('LOCAL_ONLY', 'APPROVED_REMOTE_CONTEXT')")
        if permitted_disclosure:
            clauses.append("s.disclosure_policy = ANY(%s)")
            params.append(permitted_disclosure)
    if source_type:
        clauses.append("s.source_type = %s")
        params.append(source_type)
    if authority_type:
        clauses.append("s.authority_type = %s")
        params.append(authority_type)
    if status:
        clauses.append("s.status = %s")
        params.append(status)
    if author:
        clauses.append("s.authors::text ILIKE %s ESCAPE '\\'")
        params.append(f"%{like_escape(author)}%")
    sql = f"""
        SELECT s.*,
               COALESCE(array_agg(DISTINCT sd.domain_id) FILTER (WHERE sd.domain_id IS NOT NULL), '{{}}') AS domains,
               COALESCE(array_agg(DISTINCT st.tag) FILTER (WHERE st.tag IS NOT NULL), '{{}}') AS tags,
               COALESCE(array_agg(DISTINCT cs.collection_id) FILTER (
                   WHERE cs.collection_id IS NOT NULL
                   AND (%s::text[] IS NULL OR cs.collection_id = ANY(%s))
               ), '{{}}') AS collections,
               EXISTS (
                   SELECT 1 FROM source_versions v
                   WHERE v.source_id = s.source_id AND v.status IN ('indexed', 'historical')
               ) AS indexed
        FROM sources s
        LEFT JOIN source_domains sd ON sd.source_id = s.source_id
        LEFT JOIN source_tags st ON st.source_id = s.source_id
        LEFT JOIN collection_sources cs ON cs.source_id = s.source_id
        WHERE {' AND '.join(clauses)}
        GROUP BY s.source_id
        ORDER BY s.title, s.source_id
    """
    if limit is not None:
        sql += " LIMIT %s OFFSET %s"
        params.extend([limit, max(int(offset), 0)])
    visible = allowed_collections
    query_params: list[Any] = [visible, visible, *params]
    with connection(dsn or settings.retrieve_dsn, settings) as conn:
        return fetch_all(conn, sql, tuple(query_params))


def get_source(settings: Settings, source_id: str, dsn: str | None = None) -> dict[str, Any]:
    with connection(dsn or settings.retrieve_dsn, settings) as conn:
        source = fetch_one(
            conn,
            """
            SELECT s.*,
                   COALESCE(array_agg(DISTINCT sd.domain_id) FILTER (WHERE sd.domain_id IS NOT NULL), '{}') AS domains,
                   COALESCE(array_agg(DISTINCT st.tag) FILTER (WHERE st.tag IS NOT NULL), '{}') AS tags,
                   COALESCE(array_agg(DISTINCT cs.collection_id) FILTER (WHERE cs.collection_id IS NOT NULL), '{}') AS collections
            FROM sources s
            LEFT JOIN source_domains sd ON sd.source_id = s.source_id
            LEFT JOIN source_tags st ON st.source_id = s.source_id
            LEFT JOIN collection_sources cs ON cs.source_id = s.source_id
            WHERE s.source_id = %s
            GROUP BY s.source_id
            """,
            (source_id,),
        )
        if not source:
            raise SourceError("Resource not found")
        versions = fetch_all(
            conn,
            """
            SELECT source_version_id, edition_label, edition_year, revision_label, content_sha256,
                   extraction_version, index_version, status, is_current, ingested_at, original_filename,
                   page_count, extraction_quality, notes
            FROM source_versions
            WHERE source_id = %s
            ORDER BY ingested_at NULLS LAST
            """,
            (source_id,),
        )
    source["versions"] = versions
    source["indexed"] = any(item["status"] in {"indexed", "historical"} for item in versions)
    return source


def normalize_relative_path(value: str) -> str:
    text = Path(str(value)).as_posix().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def match_catalog_file(record: dict[str, Any], path: Path, relative: str | None = None) -> bool:
    match = record.get("match") or {}
    name = path.name.lower().replace("+", " ").replace("_", " ").replace("-", " ")
    contains = [item.lower().replace("+", " ").replace("_", " ").replace("-", " ") for item in match.get("filename_contains") or []]
    if contains and not all(token in name for token in contains):
        return False
    excludes = [item.lower() for item in match.get("filename_excludes") or []]
    if any(token in name for token in excludes):
        return False
    suffixes = [item.lower() for item in match.get("suffixes") or []]
    if suffixes and path.suffix.lower() not in suffixes:
        return False
    expected = match.get("relative_path")
    if expected:
        if relative is None:
            return False
        if normalize_relative_path(str(expected)) != normalize_relative_path(relative):
            return False
    return bool(contains or expected)


def _strict_bool(value: Any, field: str) -> bool:
    try:
        return strict_bool(value, field)
    except PermissionError as exc:
        raise SourceError(str(exc)) from exc
