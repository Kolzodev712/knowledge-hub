from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest

from knowledge_hub.access import resolve_client
from knowledge_hub.collections import create_collection
from knowledge_hub.config import Settings
from knowledge_hub.ingestion import IngestionError, ingest_path
from knowledge_hub.lifecycle import reactivate_source, retire_source
from knowledge_hub.migrate import migrate
from knowledge_hub.retrieval import read_passage, search
from knowledge_hub.sources import get_source, register_source
from tests.fixtures.pdfgen import write_text_pdf

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _snapshot(settings: Settings) -> dict[str, int]:
    with psycopg.connect(settings.migrator_dsn) as conn:
        return {
            "sources": conn.execute("SELECT count(*) FROM sources").fetchone()[0],
            "versions": conn.execute("SELECT count(*) FROM source_versions").fetchone()[0],
            "passages": conn.execute("SELECT count(*) FROM passages").fetchone()[0],
            "memberships": conn.execute("SELECT count(*) FROM collection_sources").fetchone()[0],
            "runs": conn.execute("SELECT count(*) FROM ingestion_runs").fetchone()[0],
        }


def test_dry_run_does_not_assign_second_collection(settings: Settings, library: Path) -> None:
    create_collection(settings, "second-dry", title="Second dry")
    target = library / "dry-share.md"
    target.write_text("# Dry\n\nDry-run collection phrase DRY-SHARE-1.\n", encoding="utf-8")
    first = ingest_path(settings, target, collection="test")
    before = _snapshot(settings)
    preview = ingest_path(settings, target, collection="second-dry", dry_run=True)
    after = _snapshot(settings)
    assert preview["dry_run"] is True
    assert before == after
    source = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    assert "second-dry" not in source["collections"]


def test_indexing_denied_before_read(settings: Settings, library: Path) -> None:
    register_source(
        settings,
        {
            "source_id": "denied-index",
            "title": "Denied",
            "indexing_permitted": False,
        },
    )
    target = library / "denied.md"
    target.write_text("# Denied\n\nShould not be indexed DENY-INDEX-1.\n", encoding="utf-8")
    with pytest.raises(IngestionError, match="Indexing is not permitted"):
        ingest_path(settings, target, source_id="denied-index", collection="test")
    assert search(settings, "DENY-INDEX-1", operator=True)["results"] == []


def test_title_update_preserves_permissions(settings: Settings) -> None:
    register_source(
        settings,
        {
            "source_id": "keep-perms",
            "title": "Original",
            "indexing_permitted": False,
            "external_disclosure_permitted": False,
            "disclosure_policy": "LOCAL_ONLY",
        },
    )
    register_source(settings, {"source_id": "keep-perms", "title": "Renamed"})
    source = get_source(settings, "keep-perms", dsn=settings.ingest_dsn)
    assert source["title"] == "Renamed"
    assert source["indexing_permitted"] is False
    assert source["disclosure_policy"] == "LOCAL_ONLY"


def test_identical_content_different_paths_stay_distinct(settings: Settings, library: Path) -> None:
    first = library / "one" / "same.md"
    second = library / "two" / "same.md"
    first.parent.mkdir(exist_ok=True)
    second.parent.mkdir(exist_ok=True)
    text = "# Same\n\nIdentical body DISTINCT-HASH-1.\n"
    first.write_text(text, encoding="utf-8")
    second.write_text(text, encoding="utf-8")
    a = ingest_path(settings, first, collection="test")
    b = ingest_path(settings, second, collection="test")
    assert a["source_id"] != b["source_id"]


def test_client_budget_and_private_provenance(settings: Settings, library: Path) -> None:
    target = library / "secret-path" / "internal-name.md"
    target.parent.mkdir(exist_ok=True)
    target.write_text("# Secret\n\n" + ("budget text " * 80) + " PRIVATE-PATH-MARKER.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    client = resolve_client(settings, client_id="test-local")
    limited = client.__class__(**{**client.__dict__, "read_chars_max": 200})
    found = search(settings, "PRIVATE-PATH-MARKER", client=limited)
    assert found["results"]
    blob = json.dumps(found)
    assert "secret-path" not in blob
    assert "internal-name.md" not in blob
    assert found["returned_chars"] <= 200
    assert len(found["results"][0]["excerpt"]) <= 200


def test_pdf_continuation_uses_second_page(settings: Settings, library: Path) -> None:
    pdf = library / "pages.pdf"
    write_text_pdf(
        pdf,
        [
            "Section Alpha starts on page one and continues",
            "onto page two before Section Beta begins later. SECTION-BETA-PAGE",
        ],
    )
    # Force headings by using heading-like lines.
    write_text_pdf(
        pdf,
        [
            "Section Alpha Heading\nSection Alpha starts on page one and continues with PAGEONEONLY.",
            "continued section text PAGE-TWO-CONT.\nSection Beta Heading\nSection B begins later on page two.",
        ],
    )
    result = ingest_path(settings, pdf, collection="test")
    found = search(settings, "PAGE-TWO-CONT", source_ids=[result["source_id"]], operator=True)
    assert found["results"]
    assert found["results"][0]["page_start"] == 2


def test_unicode_queries(settings: Settings, library: Path) -> None:
    target = library / "bg.md"
    target.write_text("# Бележка\n\nОперативната фраза е СКЛАД-ЮГ-04 в края на текста.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    found = search(settings, "Оперативната фраза", operator=True)
    assert found["results"]
    spanish_doc = library / "es.md"
    spanish_doc.write_text("# Nota\n\nMantener la sala de bombas lista para inspección.\n", encoding="utf-8")
    ingest_path(settings, spanish_doc, collection="test")
    spanish = search(settings, "sala de bombas", operator=True)
    assert spanish["results"]
    english = library / "en.md"
    english.write_text("# Note\n\nKeep the pump room ready for inspection.\n", encoding="utf-8")
    ingest_path(settings, english, collection="test")
    assert search(settings, "pump room ready", operator=True)["results"]
    marker = search(settings, "СКЛАД-ЮГ-04", operator=True)
    assert marker["results"]
    first = search(settings, "Оперативната фраза", operator=True, limit=1, offset=0)
    second = search(settings, "Оперативната фраза", operator=True, limit=1, offset=1)
    if first["results"] and second["results"]:
        assert first["results"][0]["passage_id"] != second["results"][0]["passage_id"]


def test_revoked_passage_cannot_be_read(settings: Settings, library: Path) -> None:
    target = library / "revoke.md"
    target.write_text("# Revoke\n\nRevocation phrase REVOKE-PASS-1.\n", encoding="utf-8")
    result = ingest_path(settings, target, collection="test")
    found = search(settings, "REVOKE-PASS-1", operator=True)
    passage_id = found["results"][0]["passage_id"]
    retire_source(settings, result["source_id"], confirm=True)
    client = resolve_client(settings, client_id="test-local")
    with pytest.raises(Exception, match="not found"):
        read_passage(settings, passage_id, client=client)
    reactivate_source(settings, result["source_id"], confirm=True)


def test_upgrade_from_schema_v3(settings: Settings) -> None:
    dbname = "kh_upgrade_" + settings.migrator_dsn.rsplit("/", 1)[-1][-8:]
    admin = settings.migrator_dsn.rsplit("/", 1)[0] + "/postgres"
    # Use the disposable instance only.
    host_dsn = settings.migrator_dsn
    admin_dsn = host_dsn.replace(host_dsn.rsplit("/", 1)[-1], "postgres")
    # Migrator cannot create databases; use the test superuser DSN from the same host/port.
    from tests.conftest import TEST_PORT

    super_dsn = f"postgresql://postgres:test-super@127.0.0.1:{TEST_PORT}/postgres"
    with psycopg.connect(super_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{dbname}"')
        conn.execute(f'GRANT CONNECT, CREATE ON DATABASE "{dbname}" TO kh_migrator')
        conn.execute(f'GRANT CONNECT ON DATABASE "{dbname}" TO kh_ingest, kh_retrieve')
    with psycopg.connect(super_dsn.rsplit("/", 1)[0] + f"/{dbname}", autocommit=True) as conn:
        conn.execute("GRANT USAGE, CREATE ON SCHEMA public TO kh_migrator")
        conn.execute("GRANT USAGE ON SCHEMA public TO kh_ingest, kh_retrieve")
    upgrade = Settings(**{**settings.__dict__, "migrator_dsn": settings.migrator_dsn.rsplit("/", 1)[0] + "/" + dbname, "retrieve_dsn": settings.retrieve_dsn.rsplit("/", 1)[0] + "/" + dbname, "ingest_dsn": settings.ingest_dsn.rsplit("/", 1)[0] + "/" + dbname})
    try:
        migrate(upgrade, through=3)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            conn.execute(
                """
                INSERT INTO sources (source_id, title, source_type, authority_type, disclosure_policy, status)
                VALUES ('legacy-one', 'Legacy One', 'document', 'unspecified', 'APPROVED_REMOTE_CONTEXT', 'indexed')
                """
            )
            conn.execute(
                """
                INSERT INTO source_versions (
                    source_version_id, source_id, content_sha256, extraction_version, status, original_filename, page_count
                ) VALUES
                ('legacy-one:aaa:extract-3', 'legacy-one', 'aaa', 'extract-3', 'superseded', 'legacy.md', 1),
                ('legacy-one:bbb:extract-3', 'legacy-one', 'bbb', 'extract-3', 'indexed', 'legacy.md', 1)
                """
            )
            conn.execute(
                """
                INSERT INTO documents (document_id, source_version_id, format, original_locator)
                VALUES ('legacy-doc', 'legacy-one:bbb:extract-3', 'markdown', 'legacy-one')
                """
            )
            conn.execute(
                """
                INSERT INTO passages (
                    passage_id, source_id, source_version_id, document_id, ordinal, content,
                    content_sha256, content_type, extraction_quality, provenance
                ) VALUES (
                    'legacy-one:bbb:extract-3:p:0', 'legacy-one', 'legacy-one:bbb:extract-3', 'legacy-doc', 0,
                    'Legacy passage LEGACY-KEEP-1', 'ccc', 'prose', 'good', 'legacy-one legacy.md'
                )
                """
            )
            conn.commit()
        applied = migrate(upgrade)
        assert 4 in applied and 5 in applied and 6 in applied and 7 in applied
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            statuses = {
                row[0]: row[1]
                for row in conn.execute("SELECT source_version_id, status FROM source_versions WHERE source_id = 'legacy-one'")
            }
            current = conn.execute(
                "SELECT count(*) FROM source_versions WHERE source_id = 'legacy-one' AND is_current"
            ).fetchone()[0]
            membership = conn.execute(
                "SELECT collection_id FROM collection_sources WHERE source_id = 'legacy-one'"
            ).fetchone()
            passage = conn.execute("SELECT content FROM passages WHERE passage_id = 'legacy-one:bbb:extract-3:p:0'").fetchone()
            disclosure = conn.execute(
                "SELECT disclosure_policy, external_disclosure_permitted FROM sources WHERE source_id = 'legacy-one'"
            ).fetchone()
        assert statuses["legacy-one:aaa:extract-3"] == "historical"
        assert statuses["legacy-one:bbb:extract-3"] == "indexed"
        assert current == 1
        assert membership[0] == "legacy-import"
        assert passage[0] == "Legacy passage LEGACY-KEEP-1"
        assert disclosure[1] is False
        with psycopg.connect(upgrade.retrieve_dsn) as conn:
            with pytest.raises(Exception):
                conn.execute("INSERT INTO domains (domain_id, title) VALUES ('x', 'x')")
                conn.commit()
        migrate(upgrade)
        again = migrate(upgrade)
        assert again == []
    finally:
        with psycopg.connect(super_dsn, autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                (dbname,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{dbname}"')


def test_upgrade_from_schema_v5(settings: Settings) -> None:
    from tests.conftest import TEST_PORT

    dbname = "kh_v5_" + settings.migrator_dsn.rsplit("/", 1)[-1][-8:]
    super_dsn = f"postgresql://postgres:test-super@127.0.0.1:{TEST_PORT}/postgres"
    with psycopg.connect(super_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{dbname}"')
        conn.execute(f'GRANT CONNECT, CREATE ON DATABASE "{dbname}" TO kh_migrator')
        conn.execute(f'GRANT CONNECT ON DATABASE "{dbname}" TO kh_ingest, kh_retrieve')
    with psycopg.connect(super_dsn.rsplit("/", 1)[0] + f"/{dbname}", autocommit=True) as conn:
        conn.execute("GRANT USAGE, CREATE ON SCHEMA public TO kh_migrator")
        conn.execute("GRANT USAGE ON SCHEMA public TO kh_ingest, kh_retrieve")
    upgrade = Settings(
        **{
            **settings.__dict__,
            "migrator_dsn": settings.migrator_dsn.rsplit("/", 1)[0] + "/" + dbname,
            "retrieve_dsn": settings.retrieve_dsn.rsplit("/", 1)[0] + "/" + dbname,
            "ingest_dsn": settings.ingest_dsn.rsplit("/", 1)[0] + "/" + dbname,
        }
    )
    try:
        migrate(upgrade, through=5)
        applied = migrate(upgrade)
        assert applied == [6, 7]
        assert migrate(upgrade) == []
    finally:
        with psycopg.connect(super_dsn, autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                (dbname,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{dbname}"')
