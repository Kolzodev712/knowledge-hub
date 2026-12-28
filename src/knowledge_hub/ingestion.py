"""Deterministic, transactional document ingestion."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from knowledge_hub.collections import CollectionError
from knowledge_hub.config import FTS_CONFIGS, Settings, load_json
from knowledge_hub.db import connection, execute, fetch_all, fetch_one
from knowledge_hub.extraction import (
    EXTRACTION_VERSION,
    INDEX_VERSION,
    ExtractedPage,
    ExtractedSection,
    ExtractionError,
    ExtractionResult,
    content_sha256,
    file_sha256,
)
from knowledge_hub.permissions import (
    PermissionError,
    indexing_denied,
    merge_omitted_metadata,
    normalize_permissions,
)
from knowledge_hub.privacy import (
    PrivacyError,
    path_inside_git_worktree,
    resolve_under_library,
    should_skip_dir,
    supported_suffix,
)
from knowledge_hub.segmentation import segment_extraction
from knowledge_hub.sources import SourceError, match_catalog_file, normalize_relative_path
from knowledge_hub.versions import invalidate_external_disclosure, lock_source, promote_current


class IngestionError(RuntimeError):
    """Raised when ingestion cannot proceed."""


def discover_files(root: Path, settings: Settings) -> tuple[list[Path], list[dict[str, str]]]:
    files: list[Path] = []
    skipped: list[dict[str, str]] = []
    for current, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [name for name in dirnames if not should_skip_dir(name, settings.ingest_exclude_dirs)]
        for name in filenames:
            path = Path(current) / name
            if name in settings.ingest_exclude_files:
                skipped.append({"file": name, "reason": "excluded by configuration"})
                continue
            if path.is_symlink():
                try:
                    resolve_under_library(settings.require_library_path(), path)
                except (PrivacyError, Exception):
                    skipped.append({"file": name, "reason": "symlink rejected"})
                    continue
            if not supported_suffix(path):
                skipped.append({"file": name, "reason": f"unsupported format: {path.suffix or '(none)'}"})
                continue
            files.append(path)
            if len(files) > settings.max_batch_files:
                raise IngestionError("Batch exceeds the configured file limit")
    return sorted(files), skipped


def ingest_path(
    settings: Settings,
    path: Path,
    *,
    source_id: str | None = None,
    collection: str | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    resolved = _authorize_path(settings, path)
    if not resolved.is_file():
        raise IngestionError("File not found")
    _validate_candidate(settings, resolved)
    record = _resolve_or_create_record(settings, resolved, source_id)
    if collection:
        record["collection"] = collection
    try:
        if not record.get("_unregistered"):
            record = _merge_known_permissions(settings, record)
        record = normalize_permissions(record, defaults=True)
    except PermissionError as exc:
        raise SourceError(str(exc)) from exc
    _reject_if_processing_denied(settings, record)
    _require_collection(settings, record.get("collection"), dry_run=dry_run)
    return _ingest_file(settings, resolved, record, dry_run=dry_run, force=force)


def ingest_tree(
    settings: Settings,
    path: Path,
    *,
    collection: str,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    if not collection:
        raise IngestionError("Directory ingestion requires --collection")
    root = _authorize_path(settings, path)
    if not root.is_dir():
        raise IngestionError("Directory not found")
    _require_collection(settings, collection, dry_run=dry_run)
    started = time.time()
    run_id = str(uuid.uuid4())
    files, skipped = discover_files(root, settings)
    summary: dict[str, Any] = {
        "run_id": run_id,
        "processed": [],
        "skipped": skipped,
        "failures": [],
        "dry_run": dry_run,
        "collection": collection,
    }
    for item in files:
        try:
            result = ingest_path(
                settings,
                item,
                collection=collection,
                dry_run=dry_run,
                force=force,
            )
            if result.get("skipped"):
                summary["skipped"].append(result)
            else:
                summary["processed"].append(result)
        except (ExtractionError, IngestionError, SourceError, PrivacyError, CollectionError) as exc:
            summary["failures"].append({"file": item.name, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            summary["failures"].append({"file": item.name, "error": exc.__class__.__name__})
    duration_ms = int((time.time() - started) * 1000)
    unchanged = any(item.get("reason") == "unchanged document already indexed" for item in summary["skipped"])
    status = "succeeded"
    if summary["failures"] and (summary["processed"] or unchanged):
        status = "partial"
    elif summary["failures"]:
        status = "failed"
    summary["status"] = status
    summary["duration_ms"] = duration_ms
    if not dry_run:
        _record_run(settings, run_id, summary)
    return summary


def ingest_all(settings: Settings, *, collection: str | None = None, dry_run: bool = False, force: bool = False) -> dict[str, Any]:
    library = settings.require_library_path()
    if not collection:
        raise IngestionError("Library ingestion requires --collection")
    return ingest_tree(settings, library, collection=collection, dry_run=dry_run, force=force)


def _validate_candidate(settings: Settings, path: Path) -> None:
    if not supported_suffix(path):
        raise IngestionError(f"unsupported format: {path.suffix or '(none)'}")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise IngestionError("File could not be inspected") from exc
    if size <= 0:
        raise IngestionError("Empty files are not ingested")
    if size > settings.max_file_bytes:
        raise ExtractionError("File exceeds the configured size limit")


def _authorize_path(settings: Settings, path: Path) -> Path:
    library = settings.library_path
    if settings.require_library and library is None:
        raise IngestionError("KNOWLEDGE_LIBRARY_PATH is required for ingestion")
    if library is not None:
        return resolve_under_library(library, path)
    resolved = path.expanduser().resolve()
    if path_inside_git_worktree(resolved):
        raise PrivacyError("Source files inside a Git working tree are rejected")
    return resolved


def _optional_catalog(settings: Settings) -> list[dict[str, Any]]:
    if settings.catalog_path is None or not settings.catalog_path.is_file():
        return []
    payload = load_json(settings.catalog_path)
    return list(payload["sources"] if isinstance(payload, dict) else payload)


def _library_relative(settings: Settings, path: Path) -> str | None:
    if settings.library_path is None:
        return None
    try:
        return path.resolve().relative_to(settings.library_path.resolve()).as_posix()
    except ValueError:
        return None


def _identity_key(settings: Settings, path: Path, digest: str | None = None) -> str:
    relative = _library_relative(settings, path)
    if relative is not None:
        return f"path:{relative}"
    if digest is None:
        digest = file_sha256(path)
    return f"file:{path.name}:{digest}"


def _slug_from_identity(identity: str) -> str:
    digest = uuid.uuid5(uuid.NAMESPACE_URL, identity).hex
    return f"doc-{digest[:20]}"


def _title_from_filename(path: Path) -> str:
    stem = path.stem.replace("_", " ").replace("-", " ").strip()
    return stem or path.name


def _merge_known_permissions(settings: Settings, record: dict[str, Any]) -> dict[str, Any]:
    source_id = record.get("source_id")
    if not source_id:
        return record
    with connection(settings.ingest_dsn, settings) as conn:
        row = fetch_one(conn, "SELECT * FROM sources WHERE source_id = %s", (source_id,))
    if not row:
        return normalize_permissions(record, defaults=True)
    return merge_omitted_metadata(record, dict(row))


def _reject_if_processing_denied(settings: Settings, record: dict[str, Any]) -> None:
    try:
        if indexing_denied(record):
            raise IngestionError("Indexing is not permitted for this source")
    except PermissionError as exc:
        raise SourceError(str(exc)) from exc
    source_id = record.get("source_id")
    if not source_id:
        return
    with connection(settings.ingest_dsn, settings) as conn:
        row = fetch_one(
            conn,
            "SELECT status, indexing_permitted FROM sources WHERE source_id = %s",
            (source_id,),
        )
    if not row:
        return
    if row["status"] == "retired":
        raise IngestionError("Retired documents require explicit reactivation")
    if row.get("indexing_permitted") is False:
        raise IngestionError("Indexing is not permitted for this source")


def _require_collection(settings: Settings, collection: str | None, *, dry_run: bool) -> None:
    if not collection:
        return
    with connection(settings.ingest_dsn, settings) as conn:
        exists = fetch_one(conn, "SELECT collection_id FROM collections WHERE collection_id = %s", (collection,))
    if not exists:
        raise CollectionError("Resource not found")
    _ = dry_run


def _catalog_matches(catalog: list[dict[str, Any]], path: Path, relative: str | None, source_id: str | None) -> list[dict[str, Any]]:
    if source_id:
        matches = [record for record in catalog if record.get("source_id") == source_id]
        if len(matches) > 1:
            raise IngestionError("Catalog match is ambiguous")
        return matches
    if relative is not None:
        expected = normalize_relative_path(relative)
        path_matches = [
            record
            for record in catalog
            if (record.get("match") or {}).get("relative_path")
            and normalize_relative_path(str(record["match"]["relative_path"])) == expected
        ]
        if len(path_matches) > 1:
            raise IngestionError("Catalog match is ambiguous")
        if path_matches:
            return path_matches
        filename_matches = [record for record in catalog if match_catalog_file(record, path, relative=relative)]
        if len(filename_matches) > 1:
            raise IngestionError("Catalog match is ambiguous")
        return filename_matches
    filename_matches = [record for record in catalog if match_catalog_file(record, path, relative=None)]
    if len(filename_matches) > 1:
        raise IngestionError("Catalog match is ambiguous")
    return filename_matches


def _load_database_identity(settings: Settings, *, source_id: str | None, identity: str | None) -> dict[str, Any] | None:
    with connection(settings.ingest_dsn, settings) as conn:
        by_id = fetch_one(conn, "SELECT * FROM sources WHERE source_id = %s", (source_id,)) if source_id else None
        by_identity = (
            fetch_one(conn, "SELECT * FROM sources WHERE identity_key = %s", (identity,)) if identity else None
        )
    if by_id and by_identity and by_id["source_id"] != by_identity["source_id"]:
        raise IngestionError("Conflicting source identities")
    row = by_id or by_identity
    return dict(row) if row else None


def _overlay_permissions(base: dict[str, Any], catalog: dict[str, Any] | None, database: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(base)
    for field in (
        "indexing_permitted",
        "local_retrieval_permitted",
        "external_disclosure_permitted",
        "shared_retrieval_permitted",
        "export_permitted",
    ):
        values = []
        if catalog is not None and field in catalog:
            values.append(catalog[field])
        if database is not None and field in database and database[field] is not None:
            values.append(database[field])
        if any(value is False for value in values):
            merged[field] = False
        elif values:
            merged[field] = values[0]
    return merged


def _recheck_live_permissions(settings: Settings, path: Path, record: dict[str, Any]) -> dict[str, Any]:
    source_id = record.get("source_id")
    explicit = None if record.get("_unregistered") else source_id
    try:
        return _resolve_or_create_record(settings, path, explicit)
    except IngestionError as exc:
        if str(exc) == "Unknown source_id":
            return _resolve_or_create_record(settings, path, None)
        raise


def _resolve_or_create_record(settings: Settings, path: Path, source_id: str | None) -> dict[str, Any]:
    catalog = _optional_catalog(settings)
    relative = _library_relative(settings, path)
    identity = f"path:{relative}" if relative is not None else None
    catalog_matches = _catalog_matches(catalog, path, relative, source_id)
    if source_id and not catalog_matches:
        path_matches = _catalog_matches(catalog, path, relative, None) if relative is not None or catalog else []
        if path_matches and path_matches[0].get("source_id") not in {None, source_id}:
            raise IngestionError("Conflicting source identities")
    catalog_record = catalog_matches[0] if catalog_matches else None
    database = _load_database_identity(
        settings,
        source_id=source_id or (str(catalog_record["source_id"]) if catalog_record and catalog_record.get("source_id") else None),
        identity=identity,
    )
    if catalog_record and database and catalog_record.get("source_id") and catalog_record["source_id"] != database["source_id"]:
        raise IngestionError("Conflicting source identities")
    if source_id and database and database["source_id"] != source_id:
        raise IngestionError("Conflicting source identities")
    if source_id and catalog_record and catalog_record.get("source_id") and catalog_record["source_id"] != source_id:
        raise IngestionError("Conflicting source identities")
    if catalog_record:
        enriched = dict(catalog_record)
        if identity:
            enriched["identity_key"] = identity
        if database:
            for key, value in database.items():
                enriched.setdefault(key, value)
        return _overlay_permissions(enriched, catalog_record, database)
    if database:
        resolved = dict(database)
        if identity:
            resolved.setdefault("identity_key", identity)
        return resolved
    if source_id:
        raise IngestionError("Unknown source_id")
    return {
        "source_id": _slug_from_identity(identity or f"pending:{path.name}"),
        "title": _title_from_filename(path),
        "authors": [],
        "source_type": "document",
        "authority_type": "unspecified",
        "disclosure_policy": "LOCAL_ONLY",
        "external_disclosure_permitted": False,
        "indexing_permitted": True,
        "local_retrieval_permitted": True,
        "identity_key": identity,
        "metadata_provenance": {"title": "filename"},
        "source_origin": "operator-import",
        "processing_basis": "operator-selected-import",
        "_unregistered": True,
    }


def _extract_isolated(settings: Settings, path: Path) -> ExtractionResult:
    command = [
        sys.executable,
        "-m",
        "knowledge_hub.extract_worker",
        str(path),
        str(settings.max_pages),
    ]
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=settings.extract_timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise ExtractionError("Extraction exceeded the configured time limit") from exc
    try:
        payload = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise ExtractionError("Extraction worker returned an invalid result") from exc
    if completed.returncode != 0 or payload.get("error"):
        raise ExtractionError(str(payload.get("error") or "Extraction failed"))
    return ExtractionResult(
        format=payload["format"],
        pages=[ExtractedPage(**page) for page in payload.get("pages") or []],
        sections=[ExtractedSection(**section) for section in payload.get("sections") or []],
        text=payload.get("text") or "",
        quality=payload.get("quality") or "unknown",
        limitations=list(payload.get("limitations") or []),
        page_count=int(payload.get("page_count") or 0),
        sha256=payload.get("sha256") or "",
        extraction_version=payload.get("extraction_version") or EXTRACTION_VERSION,
        embedded_metadata=dict(payload.get("embedded_metadata") or {}),
    )


def _apply_embedded_metadata(record: dict[str, Any], extraction: ExtractionResult, path: Path) -> dict[str, Any]:
    updated = dict(record)
    provenance = dict(updated.get("metadata_provenance") or {})
    explicit_title = provenance.get("title") == "user" or (
        not updated.get("_unregistered") and bool(updated.get("title"))
    )
    embedded_title = extraction.embedded_metadata.get("title")
    if explicit_title:
        provenance["title"] = provenance.get("title") or "user"
    elif embedded_title:
        updated["title"] = embedded_title
        provenance["title"] = "embedded"
    elif not updated.get("title"):
        updated["title"] = _title_from_filename(path)
        provenance["title"] = "filename"
    author = extraction.embedded_metadata.get("author")
    explicit_authors = provenance.get("authors") == "user" or (
        not updated.get("_unregistered") and bool(updated.get("authors"))
    )
    if explicit_authors:
        provenance["authors"] = provenance.get("authors") or "user"
    elif author and not updated.get("authors"):
        updated["authors"] = [author]
        provenance["authors"] = "embedded"
    elif "authors" not in provenance:
        provenance["authors"] = "unknown" if not updated.get("authors") else provenance.get("authors", "user")
    updated["metadata_provenance"] = provenance
    return updated


def _compatible_lookup(conn: Any, source_id: str, digest: str) -> dict[str, Any] | None:
    return fetch_one(
        conn,
        """
        SELECT v.source_id, v.source_version_id, v.status, s.status AS source_status,
               s.indexing_permitted, v.is_current, s.external_disclosure_permitted
        FROM sources s
        LEFT JOIN source_versions v
          ON v.source_id = s.source_id
         AND v.content_sha256 = %s
         AND v.extraction_version = %s
         AND v.index_version = %s
         AND v.status IN ('indexed', 'historical')
        WHERE s.source_id = %s
        """,
        (digest, EXTRACTION_VERSION, INDEX_VERSION, source_id),
    )


def _ingest_file(
    settings: Settings,
    path: Path,
    record: dict[str, Any],
    *,
    dry_run: bool,
    force: bool,
) -> dict[str, Any]:
    collection = record.get("collection")
    source_id = record.get("source_id")
    digest = file_sha256(path)
    if not record.get("identity_key"):
        record["identity_key"] = _identity_key(settings, path, digest)
        if record.get("_unregistered") and str(record.get("source_id") or "").startswith("doc-"):
            record["source_id"] = _slug_from_identity(record["identity_key"])
    source_id = record.get("source_id")

    with connection(settings.ingest_dsn, settings) as conn:
        current = _compatible_lookup(conn, source_id, digest) if source_id else None
        if current and current["source_status"] == "retired":
            raise IngestionError("Retired documents require explicit reactivation")
        if current and current.get("indexing_permitted") is False:
            raise IngestionError("Indexing is not permitted for this source")
        if current and current.get("source_version_id") and current.get("is_current") and not force:
            planned = {
                "source_id": current["source_id"],
                "source_version_id": current["source_version_id"],
                "file": path.name,
                "skipped": True,
                "reason": "unchanged document already indexed",
                "collection": collection,
                "dry_run": dry_run,
                "planned_collection_assignment": bool(collection),
            }
            if dry_run:
                return planned
            if _commit_membership_and_current(
                settings,
                current["source_id"],
                current["source_version_id"],
                collection,
                path=path,
                record=record,
            ):
                return planned

    extraction = _extract_isolated(settings, path)
    if extraction.sha256 != digest:
        raise ExtractionError("Fingerprint and extraction did not use the same document bytes")
    record = _apply_embedded_metadata(record, extraction, path)
    source_id = record["source_id"]
    version_id = f"{source_id}:{extraction.sha256[:12]}:{EXTRACTION_VERSION}:{INDEX_VERSION}"

    try:
        drafts = segment_extraction(
            extraction,
            max_chars=settings.passage_max_chars,
            overlap=settings.passage_overlap,
            max_passages=settings.max_passages,
        )
    except ValueError as exc:
        raise ExtractionError(str(exc)) from exc
    if not drafts:
        raise ExtractionError("Segmentation produced no passages")

    result = {
        "source_id": source_id,
        "source_version_id": version_id,
        "file": path.name,
        "sha256": extraction.sha256,
        "format": extraction.format,
        "page_count": extraction.page_count,
        "passage_count": len(drafts),
        "extraction_quality": extraction.quality,
        "limitations": extraction.limitations,
        "skipped": False,
        "dry_run": dry_run,
        "collection": collection,
        "metadata_provenance": record.get("metadata_provenance") or {},
    }
    if dry_run:
        return result

    relative = _library_relative(settings, path)
    fts = settings.fts_config
    if fts not in FTS_CONFIGS:
        raise IngestionError("Unsupported text-search configuration")

    with connection(settings.ingest_dsn, settings) as conn:
        lock_source(conn, source_id)
        if collection:
            exists = fetch_one(conn, "SELECT collection_id FROM collections WHERE collection_id = %s", (collection,))
            if not exists:
                raise CollectionError("Resource not found")
        source = fetch_one(
            conn,
            """
            SELECT source_id, status, indexing_permitted, disclosure_policy, external_disclosure_permitted
            FROM sources WHERE source_id = %s
            """,
            (source_id,),
        )
        if source and source["status"] == "retired":
            raise IngestionError("Retired documents require explicit reactivation")
        if source and source.get("indexing_permitted") is False:
            raise IngestionError("Indexing is not permitted for this source")
        live = _recheck_live_permissions(settings, path, record)
        if indexing_denied(record) or indexing_denied(live):
            raise IngestionError("Indexing is not permitted for this source")
        if not source:
            to_register = {key: value for key, value in record.items() if not str(key).startswith("_")}
            to_register = normalize_permissions(to_register, defaults=True)
            to_register["external_disclosure_permitted"] = False
            _register_source_conn(conn, to_register)
        else:
            execute(
                conn,
                """
                UPDATE sources
                SET title = %s,
                    metadata_provenance = %s::jsonb,
                    identity_key = COALESCE(identity_key, %s),
                    updated_at = now()
                WHERE source_id = %s AND status <> 'retired'
                """,
                (
                    record.get("title") or source_id,
                    json.dumps(record.get("metadata_provenance") or {}),
                    record.get("identity_key"),
                    source_id,
                ),
            )
        previous = fetch_all(
            conn,
            """
            SELECT source_version_id, content_sha256, status, is_current, extraction_version, index_version
            FROM source_versions
            WHERE source_id = %s AND status IN ('indexed', 'historical')
            """,
            (source_id,),
        )
        reverting = next(
            (
                row
                for row in previous
                if row["content_sha256"] == extraction.sha256
                and row.get("extraction_version") == EXTRACTION_VERSION
                and row.get("index_version") == INDEX_VERSION
            ),
            None,
        )
        current_row = next((row for row in previous if row.get("is_current")), None)
        content_changed = current_row is not None and current_row["content_sha256"] != extraction.sha256
        restoring = reverting is not None and (current_row is None or reverting["source_version_id"] != current_row["source_version_id"])
        if (content_changed or restoring) and source and source.get("external_disclosure_permitted"):
            invalidate_external_disclosure(conn, source_id)
        if reverting and not force:
            version_id = reverting["source_version_id"]
            result["source_version_id"] = version_id
            result["skipped"] = True
            result["reason"] = "previously indexed content restored as current"
        else:
            execute(
                conn,
                """
                INSERT INTO source_versions (
                    source_version_id, source_id, edition_label, edition_year, revision_label, content_sha256,
                    extraction_version, index_version, status, is_current, original_filename, relative_path, page_count,
                    extraction_quality, notes
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'staging', FALSE, %s, %s, %s, %s, %s)
                ON CONFLICT (source_version_id) DO UPDATE SET
                    status = 'staging',
                    notes = EXCLUDED.notes
                """,
                (
                    version_id,
                    source_id,
                    record.get("edition_label"),
                    record.get("edition_year"),
                    record.get("revision_label"),
                    extraction.sha256,
                    EXTRACTION_VERSION,
                    INDEX_VERSION,
                    path.name,
                    relative,
                    extraction.page_count,
                    extraction.quality,
                    "; ".join(extraction.limitations),
                ),
            )
            execute(conn, "DELETE FROM documents WHERE source_version_id = %s", (version_id,))
            document_id = f"{version_id}:doc"
            execute(
                conn,
                """
                INSERT INTO documents (document_id, source_version_id, format, original_locator)
                VALUES (%s, %s, %s, %s)
                """,
                (document_id, version_id, extraction.format, source_id),
            )
            section_ids: dict[tuple[Any, ...], str] = {}
            for index, section in enumerate(extraction.sections):
                section_id = f"{version_id}:sec:{index}"
                section_ids[(tuple(section.path), section.page_start, index)] = section_id
                execute(
                    conn,
                    """
                    INSERT INTO sections (
                        section_id, document_id, path, heading, ordinal, page_start, page_end
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        section_id,
                        document_id,
                        section.path,
                        section.heading,
                        index,
                        section.page_start,
                        section.page_end,
                    ),
                )
            for draft in drafts:
                passage_id = f"{version_id}:p:{draft.ordinal}"
                section_id = _section_id_for_draft(section_ids, draft)
                provenance = _internal_provenance(source_id, version_id, draft)
                execute(
                    conn,
                    f"""
                    INSERT INTO passages (
                        passage_id, source_id, source_version_id, document_id, section_id, ordinal,
                        section_path, pdf_page_start, pdf_page_end, printed_page_label, content,
                        content_sha256, content_type, extraction_quality, provenance, identifiers,
                        search_vector
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        setweight(to_tsvector('simple', coalesce(%s, '')), 'A')
                        || setweight(to_tsvector('simple', %s), 'A')
                        || setweight(to_tsvector('{fts}', %s), 'B')
                    )
                    """,
                    (
                        passage_id,
                        source_id,
                        version_id,
                        document_id,
                        section_id,
                        draft.ordinal,
                        draft.section_path,
                        draft.page_start,
                        draft.page_end,
                        draft.printed_page_label,
                        draft.content,
                        content_sha256(draft.content),
                        draft.content_type,
                        extraction.quality,
                        provenance,
                        draft.identifiers,
                        " ".join(draft.section_path),
                        draft.identifiers,
                        draft.content,
                    ),
                )
        promote_current(conn, source_id, version_id)
        if collection:
            execute(
                conn,
                """
                INSERT INTO collection_sources (collection_id, source_id)
                VALUES (%s, %s)
                ON CONFLICT DO NOTHING
                """,
                (collection, source_id),
            )
    return result


def _commit_membership_and_current(
    settings: Settings,
    source_id: str,
    version_id: str,
    collection: str | None,
    *,
    path: Path,
    record: dict[str, Any],
) -> bool:
    with connection(settings.ingest_dsn, settings) as conn:
        lock_source(conn, source_id)
        source = fetch_one(conn, "SELECT status, indexing_permitted FROM sources WHERE source_id = %s", (source_id,))
        if not source or source["status"] == "retired":
            raise IngestionError("Retired documents require explicit reactivation")
        if source.get("indexing_permitted") is False:
            raise IngestionError("Indexing is not permitted for this source")
        live = _recheck_live_permissions(settings, path, record)
        if indexing_denied(record) or indexing_denied(live):
            raise IngestionError("Indexing is not permitted for this source")
        version = fetch_one(
            conn,
            """
            SELECT source_version_id, status, is_current
            FROM source_versions
            WHERE source_id = %s AND source_version_id = %s
            """,
            (source_id, version_id),
        )
        if not version or version["status"] != "indexed" or version.get("is_current") is not True:
            return False
        if collection:
            exists = fetch_one(conn, "SELECT collection_id FROM collections WHERE collection_id = %s", (collection,))
            if not exists:
                raise CollectionError("Resource not found")
            execute(
                conn,
                """
                INSERT INTO collection_sources (collection_id, source_id)
                VALUES (%s, %s)
                ON CONFLICT DO NOTHING
                """,
                (collection, source_id),
            )
        return True


def _register_source_conn(conn: Any, record: dict[str, Any]) -> None:
    source_id = str(record["source_id"]).strip()
    record = normalize_permissions(record, defaults=True)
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
            %s, 'registered', %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s, %s,
            %s, %s, %s,
            %s::jsonb, %s, now()
        )
        """,
        (
            source_id,
            record["title"],
            json.dumps(record.get("authors") or []),
            record.get("publisher"),
            record.get("source_type", "document"),
            record.get("authority_type", "unspecified"),
            str(record.get("disclosure_policy") or "LOCAL_ONLY").upper(),
            record.get("canonical_url"),
            record.get("known_limitations", ""),
            record.get("rights_holder"),
            record.get("license_id"),
            record.get("license_url"),
            record.get("source_origin"),
            record.get("processing_basis"),
            record["indexing_permitted"],
            record["local_retrieval_permitted"],
            False,
            record["shared_retrieval_permitted"],
            record["export_permitted"],
            record.get("retention_notes", ""),
            json.dumps(record.get("metadata_provenance") or {}),
            record.get("identity_key"),
        ),
    )


def fetch_source_exists(settings: Settings, source_id: str) -> bool:
    with connection(settings.ingest_dsn, settings) as conn:
        row = fetch_one(conn, "SELECT source_id FROM sources WHERE source_id = %s", (source_id,))
    return row is not None


def _section_id_for_draft(section_ids: dict[tuple[Any, ...], str], draft: Any) -> str | None:
    matches = [
        (index, section_id)
        for (path, page_start, index), section_id in section_ids.items()
        if list(path) == list(draft.section_path) and (page_start == draft.page_start or page_start is None)
    ]
    if matches:
        matches.sort()
        return matches[0][1]
    fallback = [
        (index, section_id)
        for (path, _page, index), section_id in section_ids.items()
        if list(path) == list(draft.section_path)
    ]
    if fallback:
        fallback.sort()
        return fallback[0][1]
    return None


def _internal_provenance(source_id: str, version_id: str, draft: Any) -> str:
    pages = ""
    if draft.page_start is not None:
        pages = f" pages {draft.page_start}-{draft.page_end}"
    section = " / ".join(draft.section_path)
    continuation = f" part {draft.continuation + 1}" if draft.continuation else ""
    return f"{source_id} {version_id}{pages} [{section}]{continuation}"


def _record_run(settings: Settings, run_id: str, summary: dict[str, Any]) -> None:
    with connection(settings.ingest_dsn, settings) as conn:
        execute(
            conn,
            """
            INSERT INTO ingestion_runs (
                run_id, finished_at, status, files_processed, files_skipped,
                extraction_failures, validation_failures, passage_count, duration_ms, summary
            )
            VALUES (%s, now(), %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            """,
            (
                run_id,
                summary["status"],
                len(summary["processed"]),
                len(summary["skipped"]),
                len(summary["failures"]),
                0,
                sum(item.get("passage_count", 0) for item in summary["processed"]),
                summary["duration_ms"],
                json.dumps(
                    {
                        "processed": [
                            {
                                "source_id": item.get("source_id"),
                                "passages": item.get("passage_count"),
                            }
                            for item in summary["processed"]
                        ],
                        "failures": [{"error": item.get("error")} for item in summary["failures"]],
                    }
                ),
            ),
        )


def set_external_disclosure(settings: Settings, source_id: str, *, permitted: bool, confirm: bool) -> dict[str, Any]:
    if not confirm:
        raise IngestionError("Changing disclosure requires --confirm")
    if not isinstance(permitted, bool):
        raise IngestionError("permitted must be a boolean")
    with connection(settings.ingest_dsn, settings) as conn:
        lock_source(conn, source_id)
        source = fetch_one(conn, "SELECT source_id, status FROM sources WHERE source_id = %s", (source_id,))
        if not source:
            raise IngestionError("Resource not found")
        if permitted and source["status"] != "indexed":
            raise IngestionError("External disclosure can be granted only for an indexed current edition")
        execute(
            conn,
            """
            UPDATE sources
            SET external_disclosure_permitted = %s,
                disclosure_policy = CASE
                    WHEN %s IS TRUE THEN 'APPROVED_REMOTE_CONTEXT'
                    WHEN disclosure_policy = 'APPROVED_REMOTE_CONTEXT' THEN 'LOCAL_ONLY'
                    ELSE disclosure_policy
                END,
                updated_at = now()
            WHERE source_id = %s
            """,
            (permitted, permitted, source_id),
        )
    return {
        "source_id": source_id,
        "external_disclosure_permitted": permitted,
        "disclosure_policy": "APPROVED_REMOTE_CONTEXT" if permitted else "LOCAL_ONLY",
    }
