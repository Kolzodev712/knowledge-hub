from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest

from knowledge_hub.access import parse_client_profile, resolve_client
from knowledge_hub.collections import CollectionError, create_collection
from knowledge_hub.config import Settings
from knowledge_hub.ingestion import IngestionError, ingest_path, ingest_tree, set_external_disclosure
from knowledge_hub.lifecycle import reactivate_source, retire_source
from knowledge_hub.migrate import migrate
from knowledge_hub.retrieval import RetrievalError, read_passage, search
from knowledge_hub.sources import SourceError, get_source, register_source
from knowledge_hub.status import knowledge_status


def _counts(settings: Settings) -> dict[str, int]:
    with psycopg.connect(settings.migrator_dsn) as conn:
        return {
            "sources": conn.execute("SELECT count(*) FROM sources").fetchone()[0],
            "versions": conn.execute("SELECT count(*) FROM source_versions").fetchone()[0],
            "passages": conn.execute("SELECT count(*) FROM passages").fetchone()[0],
        }


def test_catalog_denial_blocks_first_import_before_hash(
    settings: Settings, library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog = tmp_path / "catalog.json"
    catalog.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "source_id": "denied-first",
                        "title": "Denied first",
                        "indexing_permitted": False,
                        "match": {"relative_path": "denied-first.md"},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    configured = Settings(**{**settings.__dict__, "catalog_path": catalog})
    target = library / "denied-first.md"
    target.write_text("# Denied\n\nMust not hash DENY-FIRST-1.\n", encoding="utf-8")
    hashed = {"called": False}
    extracted = {"called": False}

    def spy_hash(path: Path) -> str:
        hashed["called"] = True
        raise AssertionError("denied document was hashed")

    def spy_extract(*_args, **_kwargs):
        extracted["called"] = True
        raise AssertionError("denied document was extracted")

    monkeypatch.setattr("knowledge_hub.ingestion.file_sha256", spy_hash)
    monkeypatch.setattr("knowledge_hub.ingestion._extract_isolated", spy_extract)
    before = _counts(settings)
    with pytest.raises(IngestionError, match="Indexing is not permitted"):
        ingest_path(configured, target, collection="test")
    with pytest.raises(IngestionError, match="Indexing is not permitted"):
        ingest_path(configured, target, collection="test", dry_run=True)
    with pytest.raises(IngestionError, match="Indexing is not permitted"):
        ingest_path(configured, target, collection="test", force=True)
    assert hashed["called"] is False
    assert extracted["called"] is False
    assert _counts(settings) == before


def test_string_permission_is_rejected_on_register(settings: Settings) -> None:
    with pytest.raises(SourceError, match="boolean"):
        register_source(
            settings,
            {"source_id": "string-perm", "title": "String", "indexing_permitted": "false"},
        )


def test_partial_update_preserves_bibliographic_metadata(settings: Settings) -> None:
    register_source(
        settings,
        {
            "source_id": "keep-meta",
            "title": "Keep Meta",
            "authors": ["Ada"],
            "publisher": "Example Press",
            "source_type": "manual",
            "canonical_url": "https://example.invalid/keep",
            "known_limitations": "synthetic",
            "metadata_provenance": {"title": "user"},
            "tags": ["alpha"],
        },
    )
    register_source(
        settings,
        {
            "source_id": "keep-meta",
            "title": "Keep Meta Renamed",
            "external_disclosure_permitted": True,
            "disclosure_policy": "APPROVED_REMOTE_CONTEXT",
        },
    )
    source = get_source(settings, "keep-meta", dsn=settings.ingest_dsn)
    assert source["title"] == "Keep Meta Renamed"
    assert source["authors"] == ["Ada"]
    assert source["publisher"] == "Example Press"
    assert source["source_type"] == "manual"
    assert source["canonical_url"] == "https://example.invalid/keep"
    assert source["known_limitations"] == "synthetic"
    assert "alpha" in source["tags"]
    assert source["external_disclosure_permitted"] is False
    assert source["disclosure_policy"] == "LOCAL_ONLY"


def test_dry_run_rejects_missing_collection(settings: Settings, library: Path) -> None:
    target = library / "dry-missing.md"
    target.write_text("# Dry\n\nDry missing collection DRY-MISS-1.\n", encoding="utf-8")
    before = _counts(settings)
    with pytest.raises(CollectionError):
        ingest_path(settings, target, collection="missing-dry", dry_run=True)
    assert _counts(settings) == before


def test_git_worktree_rejected_when_library_optional(settings: Settings, tmp_path: Path) -> None:
    repo = tmp_path / "git-lib"
    repo.mkdir()
    (repo / ".git").mkdir()
    target = repo / "inside.md"
    target.write_text("# Git\n\nGit phrase GIT-REJECT-1.\n", encoding="utf-8")
    configured = Settings(**{**settings.__dict__, "library_path": None, "require_library": False})
    with pytest.raises(Exception, match="Git working tree"):
        ingest_path(configured, target, collection="test")


def test_restore_retire_reactivate_preserves_selected_edition(settings: Settings, library: Path) -> None:
    target = library / "lifecycle.md"
    target.write_text("# Life\n\nOriginal phrase LIFE-A-1.\n", encoding="utf-8")
    first = ingest_path(settings, target, collection="test")
    target.write_text("# Life\n\nReplacement phrase LIFE-B-1.\n", encoding="utf-8")
    second = ingest_path(settings, target, collection="test")
    target.write_text("# Life\n\nOriginal phrase LIFE-A-1.\n", encoding="utf-8")
    restored = ingest_path(settings, target, collection="test")
    assert restored["source_version_id"] == first["source_version_id"]
    found = search(settings, "LIFE-A-1", current_only=True, operator=True)
    assert found["results"]
    assert all(item["source_version_id"] == first["source_version_id"] for item in found["results"])
    hidden = search(settings, "LIFE-B-1", current_only=True, operator=True)
    assert hidden["results"] == []
    historical = search(settings, "LIFE-B-1", current_only=False, operator=True)
    assert historical["results"]
    retire_source(settings, first["source_id"], confirm=True)
    reactivate_source(settings, first["source_id"], confirm=True)
    source = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    current = [item for item in source["versions"] if item["is_current"]]
    indexed = [item for item in source["versions"] if item["status"] == "indexed"]
    assert len(current) == 1
    assert len(indexed) == 1
    assert current[0]["source_version_id"] == first["source_version_id"]
    again = search(settings, "LIFE-A-1", current_only=True, operator=True)
    assert again["results"]
    assert search(settings, "LIFE-B-1", current_only=True, operator=True)["results"] == []
    assert second["source_version_id"] != first["source_version_id"]


def test_external_disclosure_lifecycle(settings: Settings, library: Path) -> None:
    target = library / "disclose.md"
    target.write_text("# Disclose\n\nPrivate phrase DISC-A-1.\n", encoding="utf-8")
    first = ingest_path(settings, target, collection="test")
    remote = resolve_client(settings, client_id="test-remote-model")
    local = resolve_client(settings, client_id="test-local")
    assert search(settings, "DISC-A-1", client=remote)["results"] == []
    target.write_text("# Disclose\n\nRedacted phrase DISC-B-1.\n", encoding="utf-8")
    second = ingest_path(settings, target, collection="test")
    set_external_disclosure(settings, first["source_id"], permitted=True, confirm=True)
    approved = search(settings, "DISC-B-1", client=remote)
    assert approved["results"]
    passage_id = approved["results"][0]["passage_id"]
    assert read_passage(settings, passage_id, client=remote)["content"]
    historical_local = search(settings, "DISC-A-1", client=local)
    assert historical_local["results"]
    assert search(settings, "DISC-A-1", client=remote)["results"] == []
    target.write_text("# Disclose\n\nPrivate phrase DISC-A-1.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    source = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    assert source["external_disclosure_permitted"] is False
    assert search(settings, "DISC-A-1", client=remote)["results"] == []
    set_external_disclosure(settings, first["source_id"], permitted=True, confirm=True)
    reapproved = search(settings, "DISC-A-1", client=remote)
    assert reapproved["results"]
    known = reapproved["results"][0]["passage_id"]
    set_external_disclosure(settings, first["source_id"], permitted=False, confirm=True)
    assert search(settings, "DISC-A-1", client=remote)["results"] == []
    with pytest.raises(RetrievalError, match="not found"):
        read_passage(settings, known, client=remote)
    status = knowledge_status(settings, client=remote)
    assert search(settings, "DISC-A-1", client=remote)["results"] == []
    assert status["availability"] == "available"
    assert second["source_version_id"] != first["source_version_id"]


def test_search_limit_default_respects_client_ceiling(settings: Settings, library: Path) -> None:
    target = library / "limit.md"
    target.write_text("# Limit\n\nLimit phrase LIMIT-CEIL-1.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    client = parse_client_profile(
        {
            "client_id": "tight-reader",
            "allowed_collections": ["test"],
            "local_inference": True,
            "search_limit_max": 2,
        }
    )
    found = search(settings, "LIMIT-CEIL-1", client=client)
    assert found["pagination"]["limit"] == 2
    with pytest.raises(RetrievalError, match="limit must be between"):
        search(settings, "LIMIT-CEIL-1", client=client, limit=3)


def test_character_budget_pagination_does_not_skip(settings: Settings, library: Path) -> None:
    target = library / "budget.md"
    body = "\n\n".join(
        f"## Section {index}\n\nBudget section {index} BUDGET-PAGE token extra words here."
        for index in range(8)
    )
    target.write_text("# Budget\n\n" + body, encoding="utf-8")
    ingest_path(settings, target, collection="test")
    client = resolve_client(settings, client_id="test-local")
    limited = client.__class__(**{**client.__dict__, "read_chars_max": 80})
    wide = Settings(**{**settings.__dict__, "source_diversity": 20})
    offset = 0
    seen: list[str] = []
    pages = 0
    while pages < 12:
        page = search(wide, "BUDGET-PAGE", client=limited, limit=6, offset=offset)
        pages += 1
        ids = [item["passage_id"] for item in page["results"]]
        assert ids
        assert not set(ids) & set(seen)
        seen.extend(ids)
        next_offset = page["pagination"]["next_offset"]
        if next_offset is None:
            break
        assert next_offset == page["pagination"]["offset"] + page["pagination"]["consumed"]
        offset = next_offset
    assert pages >= 2
    assert len(seen) == len(set(seen))
    assert len(seen) >= 4


def test_populated_schema_v5_and_v6_upgrade(settings: Settings) -> None:
    from tests.conftest import TEST_PORT

    dbname = "kh_v6_" + settings.migrator_dsn.rsplit("/", 1)[-1][-8:]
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
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            conn.execute(
                """
                INSERT INTO sources (source_id, title, source_type, authority_type, disclosure_policy, status)
                VALUES ('legacy-v5', 'Legacy V5', 'document', 'unspecified', 'LOCAL_ONLY', 'indexed')
                """
            )
            conn.execute(
                """
                INSERT INTO source_versions (
                    source_version_id, source_id, content_sha256, extraction_version, status, is_current, original_filename
                ) VALUES
                ('legacy-v5:aaa:extract-3', 'legacy-v5', 'aaa', 'extract-3', 'historical', FALSE, 'legacy.md'),
                ('legacy-v5:bbb:extract-3', 'legacy-v5', 'bbb', 'extract-3', 'indexed', TRUE, 'legacy.md')
                """
            )
            conn.execute(
                """
                INSERT INTO documents (document_id, source_version_id, format, original_locator)
                VALUES ('legacy-v5-doc', 'legacy-v5:bbb:extract-3', 'markdown', 'legacy-v5')
                """
            )
            conn.execute(
                """
                INSERT INTO passages (
                    passage_id, source_id, source_version_id, document_id, ordinal, content,
                    content_sha256, content_type, extraction_quality, provenance
                ) VALUES (
                    'legacy-v5:bbb:extract-3:p:0', 'legacy-v5', 'legacy-v5:bbb:extract-3', 'legacy-v5-doc', 0,
                    'Legacy keep LEGACY-V5-1', 'ccc', 'prose', 'good', 'legacy-v5'
                )
                """
            )
            conn.commit()
        applied = migrate(upgrade)
        assert 6 in applied and 7 in applied
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            passage = conn.execute(
                "SELECT content FROM passages WHERE passage_id = 'legacy-v5:bbb:extract-3:p:0'"
            ).fetchone()
            current = conn.execute(
                "SELECT count(*) FROM source_versions WHERE source_id = 'legacy-v5' AND is_current"
            ).fetchone()[0]
            index_version = conn.execute(
                "SELECT index_version FROM source_versions WHERE source_version_id = 'legacy-v5:bbb:extract-3'"
            ).fetchone()[0]
        assert passage[0] == "Legacy keep LEGACY-V5-1"
        assert current == 1
        assert index_version == "index-3"
        migrate(upgrade, through=6)
        applied_seven = migrate(upgrade)
        assert applied_seven == []
    finally:
        with psycopg.connect(super_dsn, autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                (dbname,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{dbname}"')


def test_inconsistent_legacy_current_fails_safely(settings: Settings) -> None:
    from tests.conftest import TEST_PORT

    dbname = "kh_bad_" + settings.migrator_dsn.rsplit("/", 1)[-1][-8:]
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
        migrate(upgrade, through=6)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            conn.execute("DROP INDEX IF EXISTS source_versions_one_current_uidx")
            conn.execute(
                """
                INSERT INTO sources (source_id, title, source_type, authority_type, disclosure_policy, status)
                VALUES ('legacy-bad', 'Legacy Bad', 'document', 'unspecified', 'LOCAL_ONLY', 'indexed')
                """
            )
            conn.execute(
                """
                INSERT INTO source_versions (
                    source_version_id, source_id, content_sha256, extraction_version, status, is_current
                ) VALUES
                ('legacy-bad:aaa:extract-3', 'legacy-bad', 'aaa', 'extract-3', 'indexed', TRUE),
                ('legacy-bad:bbb:extract-3', 'legacy-bad', 'bbb', 'extract-3', 'indexed', TRUE)
                """
            )
            conn.commit()
        with pytest.raises(Exception, match="unique current version"):
            migrate(upgrade)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            versions = conn.execute("SELECT count(*) FROM source_versions WHERE source_id = 'legacy-bad'").fetchone()[0]
            applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
        assert versions == 2
        assert 7 not in applied
        assert 6 in applied
    finally:
        with psycopg.connect(super_dsn, autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                (dbname,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{dbname}"')
