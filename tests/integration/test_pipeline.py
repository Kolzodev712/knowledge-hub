from __future__ import annotations

import uuid
from dataclasses import replace
from pathlib import Path

import psycopg
import pytest

from knowledge_hub.access import resolve_client
from knowledge_hub.collections import assign_source, create_collection
from knowledge_hub.config import Settings
from knowledge_hub.documentation import documentation_lookup
from knowledge_hub.ingestion import ingest_path, ingest_tree
from knowledge_hub.lifecycle import purge_source, retire_source
from knowledge_hub.migrate import migrate
from knowledge_hub.privacy import PrivacyError
from knowledge_hub.retrieval import RetrievalError, read_passage, search
from knowledge_hub.sources import get_source, register_source
from tests.conftest import TEST_PORT, _admin_dsn
from tests.fixtures.pdfgen import write_scanned_pdf, write_text_pdf

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _register(settings: Settings, source_id: str, **extra: object) -> None:
    record = {
        "source_id": source_id,
        "title": extra.get("title", source_id),
        "authors": extra.get("authors", []),
        "source_type": extra.get("source_type", "document"),
        "authority_type": extra.get("authority_type", "unspecified"),
        "disclosure_policy": extra.get("disclosure_policy", "LOCAL_ONLY"),
        "external_disclosure_permitted": extra.get("external_disclosure_permitted", False),
        "status": "registered",
    }
    register_source(settings, record)
    assign_source(settings, "test", source_id)


def test_fresh_database_has_zero_registered_sources(settings: Settings) -> None:
    database = f"kh_fresh_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(_admin_dsn(), autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{database}"')
        conn.execute(f'GRANT CONNECT, CREATE ON DATABASE "{database}" TO kh_migrator')
        conn.execute(f'GRANT CONNECT ON DATABASE "{database}" TO kh_ingest, kh_retrieve')
    with psycopg.connect(_admin_dsn(database), autocommit=True) as conn:
        conn.execute("GRANT USAGE, CREATE ON SCHEMA public TO kh_migrator")
        conn.execute("GRANT USAGE ON SCHEMA public TO kh_ingest, kh_retrieve")
    fresh = replace(
        settings,
        migrator_dsn=f"postgresql://kh_migrator:test-migrator@127.0.0.1:{TEST_PORT}/{database}",
        ingest_dsn=f"postgresql://kh_ingest:test-ingest@127.0.0.1:{TEST_PORT}/{database}",
        retrieve_dsn=f"postgresql://kh_retrieve:test-retrieve@127.0.0.1:{TEST_PORT}/{database}",
    )
    migrate(fresh)
    with psycopg.connect(fresh.retrieve_dsn) as conn:
        count = conn.execute("SELECT count(*) FROM sources").fetchone()[0]
    assert count == 0


def test_register_source(settings: Settings) -> None:
    _register(settings, "synthetic-register")
    source = get_source(settings, "synthetic-register", dsn=settings.ingest_dsn)
    assert source["source_id"] == "synthetic-register"
    assert source["indexed"] is False


def test_arbitrary_file_ingests_without_catalog(settings: Settings, library: Path) -> None:
    target = library / "procedure.md"
    target.write_text((FIXTURES.parent.parent / "demo" / "operating-procedure.md").read_text(encoding="utf-8"), encoding="utf-8")
    result = ingest_path(settings, target, collection="test")
    assert result["skipped"] is False
    found = search(settings, "BAY-LOCK-17", collections=["test"], operator=True)
    assert found["results"]
    assert found["results"][0]["source_version_id"]


def test_ingest_markdown_and_search_identifier(settings: Settings, library: Path) -> None:
    _register(settings, "synthetic-sync")
    target = library / "sync.md"
    target.write_text((FIXTURES / "sync.md").read_text(encoding="utf-8") + "\n\nUnique sync marker SYNC-PIPE-1.\n", encoding="utf-8")
    result = ingest_path(settings, target, source_id="synthetic-sync", collection="test")
    assert result["passage_count"] >= 1
    found = search(settings, "tokio::select!", source_ids=["synthetic-sync"], operator=True)
    assert found["results"]
    passage_id = found["results"][0]["passage_id"]
    read = read_passage(settings, passage_id, operator=True)
    assert read["provenance"]
    assert read["untrusted"] is True
    assert read["instruction_authority"] == "none"
    assert "content" in read
    assert "reference" not in read


def test_repeated_ingest_is_idempotent(settings: Settings, library: Path) -> None:
    _register(settings, "synthetic-idempotent")
    target = library / "idempotent.md"
    target.write_text((FIXTURES / "sync.md").read_text(encoding="utf-8") + "\n\nUnique idempotent marker IDEMP-PIPE-1.\n", encoding="utf-8")
    first = ingest_path(settings, target, source_id="synthetic-idempotent", collection="test")
    second = ingest_path(settings, target, source_id="synthetic-idempotent", collection="test")
    assert second["skipped"] is True
    found = search(settings, "Mutex", source_ids=["synthetic-idempotent"], operator=True)
    assert found["results"]
    assert first["source_version_id"] == second["source_version_id"]


def test_same_content_two_collections_shares_passages(settings: Settings, library: Path) -> None:
    create_collection(settings, "second", title="Second")
    target = library / "shared.md"
    target.write_text("# Shared\n\nShared passage about valve CS-19.\n", encoding="utf-8")
    first = ingest_path(settings, target, collection="test")
    second = ingest_path(settings, target, collection="second")
    assert second["skipped"] is True
    assert first["source_id"] == second["source_id"]
    source = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    assert "test" in source["collections"]
    assert "second" in source["collections"]
    with psycopg.connect(settings.retrieve_dsn) as conn:
        count = conn.execute(
            "SELECT count(*) FROM passages WHERE source_id = %s",
            (first["source_id"],),
        ).fetchone()
    assert count is not None and count[0] == first["passage_count"]


def test_same_filename_different_documents(settings: Settings, library: Path) -> None:
    first_dir = library / "alpha"
    second_dir = library / "beta"
    first_dir.mkdir(exist_ok=True)
    second_dir.mkdir(exist_ok=True)
    (first_dir / "notes.md").write_text("# Alpha\n\nAlpha document code ALPHA-FILE-1.\n", encoding="utf-8")
    (second_dir / "notes.md").write_text("# Beta\n\nBeta document code BETA-FILE-2.\n", encoding="utf-8")
    one = ingest_path(settings, first_dir / "notes.md", collection="test")
    two = ingest_path(settings, second_dir / "notes.md", collection="test")
    assert one["source_id"] != two["source_id"]


def test_second_edition_is_separate(settings: Settings, library: Path) -> None:
    _register(settings, "synthetic-editions")
    first = library / "edition1.md"
    second = library / "edition2.md"
    first.write_text((FIXTURES / "sync.md").read_text(encoding="utf-8") + "\n\nEdition one marker EDITION-PIPE-1.\n", encoding="utf-8")
    ingest_path(settings, first, source_id="synthetic-editions", collection="test")
    second.write_text((FIXTURES / "sync-edition-2.md").read_text(encoding="utf-8") + "\n\nEdition two marker EDITION-PIPE-2.\n", encoding="utf-8")
    result = ingest_path(settings, second, source_id="synthetic-editions", collection="test")
    source = get_source(settings, "synthetic-editions", dsn=settings.ingest_dsn)
    statuses = {item["status"] for item in source["versions"]}
    assert "indexed" in statuses
    assert "historical" in statuses
    historical = search(
        settings,
        "Mutex",
        source_ids=["synthetic-editions"],
        source_version_id=next(item["source_version_id"] for item in source["versions"] if item["status"] == "historical"),
        operator=True,
    )
    assert historical["results"]
    assert result["skipped"] is False


def test_failed_ingest_preserves_previous(settings: Settings, library: Path) -> None:
    _register(settings, "synthetic-failure")
    good = library / "good.md"
    good.write_text((FIXTURES / "sync.md").read_text(encoding="utf-8") + "\n\nFailure marker FAIL-PIPE-1.\n", encoding="utf-8")
    first = ingest_path(settings, good, source_id="synthetic-failure", collection="test")
    bad = library / "bad.pdf"
    write_scanned_pdf(bad)
    with pytest.raises(Exception):
        ingest_path(settings, bad, source_id="synthetic-failure", collection="test")
    source = get_source(settings, "synthetic-failure", dsn=settings.ingest_dsn)
    indexed = [item for item in source["versions"] if item["status"] == "indexed"]
    assert indexed
    assert indexed[0]["source_version_id"] == first["source_version_id"]


def test_pdf_ingest_has_pages(settings: Settings, library: Path) -> None:
    _register(settings, "synthetic-pdf")
    pdf = library / "systems.pdf"
    write_text_pdf(pdf, ["False sharing happens when two cores write nearby cache lines."])
    result = ingest_path(settings, pdf, source_id="synthetic-pdf", collection="test")
    assert result["page_count"] == 1
    found = search(settings, "false sharing", source_ids=["synthetic-pdf"], operator=True)
    assert found["results"]
    assert found["results"][0]["page_start"] == 1


def test_retired_document_cannot_be_retrieved(settings: Settings, library: Path) -> None:
    target = library / "retire.md"
    target.write_text("# Retire\n\nRetire this unique phrase RETIRE-ME-22.\n", encoding="utf-8")
    result = ingest_path(settings, target, collection="test")
    retire_source(settings, result["source_id"], confirm=True)
    found = search(settings, "RETIRE-ME-22", operator=True)
    assert found["results"] == []
    again = library / "retire.md"
    with pytest.raises(Exception):
        ingest_path(settings, again, source_id=result["source_id"], collection="test")


def test_purge_removes_derived_content(settings: Settings, library: Path) -> None:
    target = library / "purge.md"
    target.write_text("# Purge\n\nPurge this unique phrase PURGE-ME-31.\n", encoding="utf-8")
    result = ingest_path(settings, target, collection="test")
    purge_source(settings, result["source_id"], confirm=True)
    found = search(settings, "PURGE-ME-31", operator=True)
    assert found["results"] == []
    assert target.exists()


def test_unauthorized_collection_search_returns_nothing(settings: Settings, library: Path) -> None:
    create_collection(settings, "secret-col", title="Secret")
    target = library / "secret.md"
    target.write_text("# Secret\n\nUnauthorized collection phrase SECRET-COL-9.\n", encoding="utf-8")
    ingest_path(settings, target, collection="secret-col")
    client = resolve_client(settings, client_id="test-local")
    found = search(settings, "SECRET-COL-9", client=client)
    assert found["results"] == []


def test_direct_restricted_passage_is_denied(settings: Settings, library: Path) -> None:
    _register(settings, "synthetic-restricted", disclosure_policy="RESTRICTED")
    target = library / "restricted.md"
    target.write_text("# Secret\n\nRestricted operational notes about widgets.\n", encoding="utf-8")
    ingest_path(settings, target, source_id="synthetic-restricted", collection="test")
    found = search(settings, "Restricted operational notes", source_ids=["synthetic-restricted"], operator=True)
    assert found["results"]
    client = resolve_client(settings, client_id="test-local")
    with pytest.raises(RetrievalError, match="not found"):
        read_passage(settings, found["results"][0]["passage_id"], client=client)


def test_local_client_remote_inference_blocks_private_default(settings: Settings, library: Path) -> None:
    target = library / "private-default.md"
    target.write_text("# Private\n\nDefault import phrase PRIVATE-DEFAULT-5.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    local = resolve_client(settings, client_id="test-local")
    remote = resolve_client(settings, client_id="test-remote-model")
    assert search(settings, "PRIVATE-DEFAULT-5", client=local)["results"]
    assert search(settings, "PRIVATE-DEFAULT-5", client=remote)["results"] == []


def test_unknown_client_is_conservative(settings: Settings, library: Path) -> None:
    target = library / "unknown-client.md"
    target.write_text("# Unknown\n\nUnknown client phrase UNKNOWN-CLIENT-3.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    unknown = resolve_client(settings, client_id="missing-client")
    assert search(settings, "UNKNOWN-CLIENT-3", client=unknown)["results"] == []


def test_non_english_document_is_searchable(settings: Settings, library: Path) -> None:
    target = library / "nota.md"
    target.write_text((FIXTURES.parent.parent / "demo" / "nota-operativa-es.md").read_text(encoding="utf-8"), encoding="utf-8")
    ingest_path(settings, target, collection="test")
    found = search(settings, "BOMBA-SUR-08", operator=True)
    assert found["results"]


def test_relevant_excerpt_from_end_of_passage(settings: Settings, library: Path) -> None:
    target = library / "long.md"
    body = "alpha " * 80 + " unique-tail-token-ZZ9 appears only at the end."
    target.write_text("# Long\n\n" + body + "\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    found = search(settings, "unique-tail-token-ZZ9", operator=True)
    assert found["results"]
    assert "unique-tail-token-ZZ9" in found["results"][0]["excerpt"]


def test_excessive_context_rejected(settings: Settings, library: Path) -> None:
    _register(settings, "synthetic-context")
    target = library / "context.md"
    target.write_text((FIXTURES / "sync.md").read_text(encoding="utf-8") + "\n\nContext marker CTX-PIPE-1.\n", encoding="utf-8")
    ingest_path(settings, target, source_id="synthetic-context", collection="test")
    found = search(settings, "Mutex", source_ids=["synthetic-context"], operator=True)
    with pytest.raises(RetrievalError):
        read_passage(settings, found["results"][0]["passage_id"], context_before=9, operator=True)


def test_sql_injection_is_parameterized(settings: Settings) -> None:
    found = search(settings, "'; DROP TABLE passages; --", operator=True)
    assert "results" in found
    with psycopg.connect(settings.retrieve_dsn) as conn:
        row = conn.execute("SELECT count(*) FROM passages").fetchone()
        assert row is not None


def test_retrieve_role_cannot_write(settings: Settings) -> None:
    with psycopg.connect(settings.retrieve_dsn) as conn:
        with pytest.raises(Exception):
            conn.execute("INSERT INTO domains (domain_id, title) VALUES ('x', 'x')")
            conn.commit()


def test_documentation_version_mismatch_without_fetch(settings: Settings) -> None:
    result = documentation_lookup(
        settings,
        ecosystem="example",
        package="widget",
        version="0.0.0-not-a-real-version",
        operator=True,
    )
    assert result["content"] is None
    assert result["version_match"] != "EXACT"


def test_ingest_rejects_path_outside_library(settings: Settings, tmp_path: Path) -> None:
    outsider = tmp_path / "outside.md"
    outsider.write_text("# Outside\n\nThis file is not in the library.\n", encoding="utf-8")
    with pytest.raises(PrivacyError):
        ingest_path(settings, outsider, collection="test")


def test_symlink_escape_rejected(settings: Settings, library: Path, tmp_path: Path) -> None:
    outsider = tmp_path / "escaped.md"
    outsider.write_text("# Escape\n\nEscaped symlink content.\n", encoding="utf-8")
    link = library / "escaped-link.md"
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(outsider)
    with pytest.raises(PrivacyError):
        ingest_path(settings, link, collection="test")


def test_recursive_directory_import(settings: Settings, library: Path) -> None:
    folder = library / "batch"
    nested = folder / "nested"
    nested.mkdir(parents=True, exist_ok=True)
    (folder / "one.md").write_text("# One\n\nBatch document ONE-BATCH.\n", encoding="utf-8")
    (nested / "two.txt").write_text("Batch document TWO-BATCH.\n", encoding="utf-8")
    (folder / "skip.bin").write_bytes(b"not a document")
    summary = ingest_tree(settings, folder, collection="test")
    assert len(summary["processed"]) >= 2
    assert any(item.get("reason", "").startswith("unsupported") for item in summary["skipped"])
    assert search(settings, "ONE-BATCH", operator=True)["results"]
    assert search(settings, "TWO-BATCH", operator=True)["results"]


def test_missing_source(settings: Settings) -> None:
    with pytest.raises(Exception):
        get_source(settings, "does-not-exist")
