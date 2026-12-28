from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from knowledge_hub.config import REPO_ROOT, Settings
from knowledge_hub.documentation import fetch_approved
from knowledge_hub.extraction import ExtractionError
from knowledge_hub.ingestion import IngestionError, ingest_path
from knowledge_hub.privacy import PrivacyError, resolve_under_library
from knowledge_hub.retrieval import search
from knowledge_hub.status import knowledge_status


def test_malformed_or_oversize_document_fails_cleanly(settings: Settings, library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = library / "huge.md"
    target.write_text("# Huge\n\n" + ("oversize payload " * 200), encoding="utf-8")
    monkeypatch.setenv("KNOWLEDGE_MAX_FILE_BYTES", "1024")
    from knowledge_hub.config import load_settings

    limited = load_settings()
    with pytest.raises((ExtractionError, IngestionError)):
        ingest_path(limited, target, collection="test")


def test_private_source_inside_repository_is_rejected() -> None:
    with pytest.raises(PrivacyError):
        resolve_under_library(REPO_ROOT, REPO_ROOT / "README.md")


def test_redirect_fetch_is_excluded(settings: Settings) -> None:
    with pytest.raises(RuntimeError, match="excluded"):
        fetch_approved(settings, "https://example.invalid/redirect")


def test_status_does_not_count_unauthorized_collections(settings: Settings, library: Path) -> None:
    target = library / "status-scope.md"
    target.write_text("# Status\n\nStatus scope phrase STATUS-SCOPE-1.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    from knowledge_hub.access import resolve_client

    unknown = resolve_client(settings, client_id="no-such-client")
    report = knowledge_status(settings, client=unknown)
    assert report["passage_count"] == 0
    assert report["collections"] == []


def test_indexed_content_survives_reconnect(settings: Settings, library: Path) -> None:
    target = library / "persist.md"
    target.write_text("# Persist\n\nPersistence phrase PERSIST-OK-1.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    with psycopg.connect(settings.retrieve_dsn) as conn:
        conn.execute("SELECT 1")
    found = search(settings, "PERSIST-OK-1", operator=True)
    assert found["results"]
