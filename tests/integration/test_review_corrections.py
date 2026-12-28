from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest

from knowledge_hub.access import parse_client_profile, resolve_client
from knowledge_hub.collections import create_collection, list_collections
from knowledge_hub.config import Settings
from knowledge_hub.evaluation import run_evaluation
from knowledge_hub.ingestion import IngestionError, ingest_path, ingest_tree, set_external_disclosure
from knowledge_hub.lifecycle import retire_source
from knowledge_hub.migrate import migrate
from knowledge_hub.retrieval import RetrievalError, read_passage, search
from knowledge_hub.sources import get_source, list_sources
from knowledge_hub.status import knowledge_status


def _schema_version(settings: Settings) -> int:
    with psycopg.connect(settings.migrator_dsn) as conn:
        row = conn.execute("SELECT max(version) FROM schema_migrations").fetchone()
    return int(row[0])


def _make_upgrade_db(settings: Settings, prefix: str) -> tuple[Settings, str, str]:
    from tests.conftest import TEST_PORT

    dbname = prefix + settings.migrator_dsn.rsplit("/", 1)[-1][-8:]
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
    return upgrade, dbname, super_dsn


def _drop_upgrade_db(dbname: str, super_dsn: str) -> None:
    with psycopg.connect(super_dsn, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
            (dbname,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{dbname}"')


def _seed_legacy_source(conn: psycopg.Connection, source_id: str, versions: list[tuple[str, str, bool]]) -> None:
    conn.execute(
        """
        INSERT INTO sources (source_id, title, source_type, authority_type, disclosure_policy, status)
        VALUES (%s, %s, 'document', 'unspecified', 'LOCAL_ONLY', 'indexed')
        """,
        (source_id, source_id),
    )
    for version_id, status, is_current in versions:
        conn.execute(
            """
            INSERT INTO source_versions (
                source_version_id, source_id, content_sha256, extraction_version, status, is_current, original_filename
            ) VALUES (%s, %s, %s, 'extract-3', %s, %s, 'legacy.md')
            """,
            (version_id, source_id, version_id.replace(":", "-"), status, is_current),
        )
        conn.execute(
            """
            INSERT INTO documents (document_id, source_version_id, format, original_locator)
            VALUES (%s, %s, 'markdown', %s)
            """,
            (f"{version_id}-doc", version_id, source_id),
        )
        conn.execute(
            """
            INSERT INTO passages (
                passage_id, source_id, source_version_id, document_id, ordinal, content,
                content_sha256, content_type, extraction_quality, provenance
            ) VALUES (%s, %s, %s, %s, 0, %s, %s, 'prose', 'good', %s)
            """,
            (
                f"{version_id}:p:0",
                source_id,
                version_id,
                f"{version_id}-doc",
                f"Keep {version_id}",
                version_id.replace(":", "-"),
                source_id,
            ),
        )


def test_repeated_catalog_denial_blocks_before_hash(
    settings: Settings, library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog = tmp_path / "catalog.json"
    catalog.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "source_id": "repeat-deny",
                        "title": "Repeat deny",
                        "indexing_permitted": True,
                        "match": {"relative_path": "repeat-deny.md"},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    configured = Settings(**{**settings.__dict__, "catalog_path": catalog})
    target = library / "repeat-deny.md"
    target.write_text("# Repeat\n\nOriginal REPEAT-DENY-1.\n", encoding="utf-8")
    first = ingest_path(configured, target, collection="test")
    before = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    catalog.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "source_id": "repeat-deny",
                        "title": "Repeat deny",
                        "indexing_permitted": False,
                        "match": {"relative_path": "repeat-deny.md"},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    target.write_text("# Repeat\n\nChanged REPEAT-DENY-2.\n", encoding="utf-8")
    hashed = {"count": 0}
    extracted = {"count": 0}
    original_hash = __import__("knowledge_hub.ingestion", fromlist=["file_sha256"]).file_sha256
    original_extract = __import__("knowledge_hub.ingestion", fromlist=["_extract_isolated"])._extract_isolated

    def spy_hash(path: Path) -> str:
        if Path(path).name == target.name:
            hashed["count"] += 1
            raise AssertionError("denied document was hashed")
        return original_hash(path)

    def spy_extract(settings_obj, path: Path):
        if Path(path).name == target.name:
            extracted["count"] += 1
            raise AssertionError("denied document was extracted")
        return original_extract(settings_obj, path)

    monkeypatch.setattr("knowledge_hub.ingestion.file_sha256", spy_hash)
    monkeypatch.setattr("knowledge_hub.ingestion._extract_isolated", spy_extract)

    with pytest.raises(IngestionError, match="Indexing is not permitted"):
        ingest_path(configured, target, collection="test")
    with pytest.raises(IngestionError, match="Indexing is not permitted"):
        ingest_path(configured, target, collection="test", dry_run=True)
    with pytest.raises(IngestionError, match="Indexing is not permitted"):
        ingest_path(configured, target, collection="test", force=True)
    batch = ingest_tree(configured, library, collection="test")
    assert any("Indexing is not permitted" in str(item.get("error")) for item in batch["failures"])
    with pytest.raises(IngestionError, match="Indexing is not permitted"):
        ingest_path(configured, target, source_id="repeat-deny", collection="test")
    assert hashed["count"] == 0
    assert extracted["count"] == 0
    after = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    assert after["versions"] == before["versions"]
    assert search(settings, "REPEAT-DENY-1", operator=True)["results"]
    assert search(settings, "REPEAT-DENY-2", operator=True)["results"] == []
    assert "test" in after["collections"]


def test_permitted_disclosure_is_consistent_across_consumer_views(
    settings: Settings, library: Path
) -> None:
    local_doc = library / "vis-local-only.md"
    remote_doc = library / "vis-approved-remote.md"
    local_doc.write_text("# Local\n\nLocal phrase LOCAL-VIS-1.\n", encoding="utf-8")
    remote_doc.write_text("# Remote\n\nRemote phrase REMOTE-VIS-1.\n", encoding="utf-8")
    create_collection(settings, "vis-check", title="Visibility")
    local = ingest_path(settings, local_doc, collection="vis-check")
    remote = ingest_path(settings, remote_doc, collection="vis-check")
    set_external_disclosure(settings, remote["source_id"], permitted=True, confirm=True)
    client = parse_client_profile(
        {
            "client_id": "local-restricted",
            "allowed_collections": ["vis-check"],
            "local_inference": True,
            "external_model_disclosure": False,
            "permitted_disclosure": ["LOCAL_ONLY"],
        }
    )
    found = search(settings, "LOCAL-VIS-1", client=client)
    hidden = search(settings, "REMOTE-VIS-1", client=client)
    sources = list_sources(
        settings,
        allowed_collections=["vis-check"],
        local_inference=True,
        external_model_disclosure=False,
        permitted_disclosure=["LOCAL_ONLY"],
    )
    collections = list_collections(
        settings,
        allowed=["vis-check"],
        local_inference=True,
        external_model_disclosure=False,
        permitted_disclosure=["LOCAL_ONLY"],
    )
    status = knowledge_status(settings, client=client)
    visible_ids = {row["source_id"] for row in sources}
    test_collection = next(item for item in collections if item["collection_id"] == "vis-check")
    assert found["results"]
    assert hidden["results"] == []
    assert visible_ids == {local["source_id"]}
    assert int(test_collection["source_count"]) == 1
    assert status["indexed_sources"] == 1
    assert status["passage_count"] >= 1
    remote_hits = search(settings, "REMOTE-VIS-1", operator=True)
    with pytest.raises(RetrievalError, match="not found"):
        read_passage(settings, remote_hits["results"][0]["passage_id"], client=client)

    retire_source(settings, local["source_id"], confirm=True)
    found_after = search(settings, "LOCAL-VIS-1", client=client)
    sources_after = list_sources(
        settings,
        allowed_collections=["vis-check"],
        local_inference=True,
        external_model_disclosure=False,
        permitted_disclosure=["LOCAL_ONLY"],
    )
    collections_after = list_collections(
        settings,
        allowed=["vis-check"],
        local_inference=True,
        external_model_disclosure=False,
        permitted_disclosure=["LOCAL_ONLY"],
    )
    status_after = knowledge_status(settings, client=client)
    test_after = next(item for item in collections_after if item["collection_id"] == "vis-check")
    assert found_after["results"] == []
    assert sources_after == []
    assert int(test_after["source_count"]) == 0
    assert status_after["indexed_sources"] == 0
    assert status_after["passage_count"] == 0


def test_populated_schema_v5_upgrade_is_independent(settings: Settings) -> None:
    upgrade, dbname, super_dsn = _make_upgrade_db(settings, "kh_v5p_")
    try:
        migrate(upgrade, through=5)
        assert _schema_version(upgrade) == 5
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            _seed_legacy_source(
                conn,
                "legacy-v5",
                [
                    ("legacy-v5:aaa:extract-3", "historical", False),
                    ("legacy-v5:bbb:extract-3", "indexed", True),
                ],
            )
            conn.commit()
        applied = migrate(upgrade)
        assert applied == [6, 7]
        assert _schema_version(upgrade) == 7
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            current = conn.execute(
                "SELECT source_version_id FROM source_versions WHERE source_id = 'legacy-v5' AND is_current"
            ).fetchall()
            passage = conn.execute(
                "SELECT content FROM passages WHERE passage_id = 'legacy-v5:bbb:extract-3:p:0'"
            ).fetchone()
        assert [row[0] for row in current] == ["legacy-v5:bbb:extract-3"]
        assert passage[0] == "Keep legacy-v5:bbb:extract-3"
        assert migrate(upgrade) == []
    finally:
        _drop_upgrade_db(dbname, super_dsn)


def test_populated_schema_v6_rollback_inconsistency_upgrade(settings: Settings) -> None:
    upgrade, dbname, super_dsn = _make_upgrade_db(settings, "kh_v6p_")
    try:
        migrate(upgrade, through=6)
        assert _schema_version(upgrade) == 6
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            current_index = conn.execute(
                "SELECT 1 FROM pg_indexes WHERE indexname = 'source_versions_one_current_uidx'"
            ).fetchone()
            assert current_index
            _seed_legacy_source(
                conn,
                "legacy-v6",
                [
                    ("legacy-v6:aaa:extract-3", "indexed", True),
                    ("legacy-v6:bbb:extract-3", "indexed", False),
                ],
            )
            conn.commit()
        applied = migrate(upgrade)
        assert applied == [7]
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            rows = {
                row[0]: (row[1], row[2])
                for row in conn.execute(
                    "SELECT source_version_id, status, is_current FROM source_versions WHERE source_id = 'legacy-v6'"
                )
            }
            passages = {
                row[0]
                for row in conn.execute("SELECT passage_id FROM passages WHERE source_id = 'legacy-v6'")
            }
        assert rows["legacy-v6:aaa:extract-3"] == ("indexed", True)
        assert rows["legacy-v6:bbb:extract-3"][0] == "historical"
        assert rows["legacy-v6:bbb:extract-3"][1] is False
        assert "legacy-v6:aaa:extract-3:p:0" in passages
        assert "legacy-v6:bbb:extract-3:p:0" in passages
    finally:
        _drop_upgrade_db(dbname, super_dsn)


def test_schema_v6_conflicting_current_fails_safely(settings: Settings) -> None:
    upgrade, dbname, super_dsn = _make_upgrade_db(settings, "kh_v6c_")
    try:
        migrate(upgrade, through=6)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            conn.execute("DROP INDEX IF EXISTS source_versions_one_current_uidx")
            _seed_legacy_source(
                conn,
                "legacy-conflict",
                [
                    ("legacy-conflict:aaa:extract-3", "indexed", True),
                    ("legacy-conflict:bbb:extract-3", "indexed", True),
                ],
            )
            conn.commit()
        with pytest.raises(Exception, match="unique current version"):
            migrate(upgrade)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            versions = conn.execute(
                "SELECT count(*) FROM source_versions WHERE source_id = 'legacy-conflict'"
            ).fetchone()[0]
            applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
        assert versions == 2
        assert 7 not in applied
        assert 6 in applied
    finally:
        _drop_upgrade_db(dbname, super_dsn)


def test_schema_v6_missing_current_recovers_unique_indexed(settings: Settings) -> None:
    upgrade, dbname, super_dsn = _make_upgrade_db(settings, "kh_v6m_")
    try:
        migrate(upgrade, through=6)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            _seed_legacy_source(
                conn,
                "legacy-missing",
                [("legacy-missing:aaa:extract-3", "indexed", False)],
            )
            conn.commit()
        migrate(upgrade)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            current = conn.execute(
                "SELECT source_version_id, status FROM source_versions WHERE source_id = 'legacy-missing' AND is_current"
            ).fetchone()
        assert current[0] == "legacy-missing:aaa:extract-3"
        assert current[1] == "indexed"
    finally:
        _drop_upgrade_db(dbname, super_dsn)


def test_retired_source_without_selection_is_preserved(settings: Settings) -> None:
    upgrade, dbname, super_dsn = _make_upgrade_db(settings, "kh_v6r_")
    try:
        migrate(upgrade, through=6)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            conn.execute(
                """
                INSERT INTO sources (source_id, title, source_type, authority_type, disclosure_policy, status)
                VALUES ('legacy-retired', 'Legacy Retired', 'document', 'unspecified', 'LOCAL_ONLY', 'retired')
                """
            )
            conn.execute(
                """
                INSERT INTO source_versions (
                    source_version_id, source_id, content_sha256, extraction_version, status, is_current
                ) VALUES
                ('legacy-retired:aaa:extract-3', 'legacy-retired', 'aaa', 'extract-3', 'retired', FALSE)
                """
            )
            conn.commit()
        migrate(upgrade)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            row = conn.execute(
                "SELECT status, is_current FROM source_versions WHERE source_version_id = 'legacy-retired:aaa:extract-3'"
            ).fetchone()
            source = conn.execute("SELECT status FROM sources WHERE source_id = 'legacy-retired'").fetchone()
        assert source[0] == "retired"
        assert row[0] == "retired"
    finally:
        _drop_upgrade_db(dbname, super_dsn)


def test_duplicate_current_before_migration_006_fails_safely(settings: Settings) -> None:
    upgrade, dbname, super_dsn = _make_upgrade_db(settings, "kh_v5d_")
    try:
        migrate(upgrade, through=5)
        assert _schema_version(upgrade) == 5
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            _seed_legacy_source(
                conn,
                "legacy-dup",
                [
                    ("legacy-dup:aaa:extract-3", "indexed", True),
                    ("legacy-dup:bbb:extract-3", "indexed", True),
                ],
            )
            conn.commit()
        with pytest.raises(Exception, match="unique current version"):
            migrate(upgrade)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
            versions = conn.execute(
                "SELECT count(*) FROM source_versions WHERE source_id = 'legacy-dup'"
            ).fetchone()[0]
        assert 6 not in applied
        assert versions == 2
    finally:
        _drop_upgrade_db(dbname, super_dsn)


def test_existing_schema_v7_reupgrade_is_idempotent(settings: Settings) -> None:
    upgrade, dbname, super_dsn = _make_upgrade_db(settings, "kh_v7p_")
    try:
        migrate(upgrade)
        assert _schema_version(upgrade) == 7
        assert migrate(upgrade) == []
    finally:
        _drop_upgrade_db(dbname, super_dsn)


def test_evaluation_detects_incorrect_retrieval_and_failed_reads(
    settings: Settings, library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = library / "eval-wrong.md"
    target.write_text("# Eval\n\nCorrect marker EVAL-OK-1.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    scenarios = tmp_path / "scenarios.json"
    scenarios.write_text(
        json.dumps(
            {
                "scenarios": [
                    {
                        "id": "wrong-passage",
                        "query": "EVAL-OK-1",
                        "collection": "test",
                        "expected_source_title": "eval wrong",
                        "k": 3,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    def fake_search(*_args, **_kwargs):
        return {
            "results": [
                {
                    "passage_id": "missing-passage",
                    "source_title": "eval wrong",
                    "citation": {"source_id": "x", "source_version_id": "y", "text": "z"},
                    "version_status": "indexed",
                    "is_current": True,
                }
            ],
            "returned_chars": 10,
        }

    monkeypatch.setattr("knowledge_hub.evaluation.search", fake_search)
    report = run_evaluation(settings, scenarios)
    assert report["failed_passage_reads"] >= 1
    assert report["passage_evidence_hit_rate"] == 0
    assert report["scenarios"][0]["evidence_hit"] is False


def test_evaluation_authorization_checks_are_executed(settings: Settings, library: Path) -> None:
    demo_lib = library / "demo-auth-eval"
    demo_lib.mkdir(exist_ok=True)
    target = demo_lib / "operating-procedure.md"
    target.write_text("# operating procedure\n\nLockout marker BAY-LOCK-17.\n", encoding="utf-8")
    try:
        create_collection(settings, "demo", title="Demo")
    except Exception as exc:
        if "already exists" not in str(exc):
            raise
    ingest_path(settings, target, collection="demo")
    report = run_evaluation(settings)
    assert report["authorization_checks"] > 0
    assert report["evaluation_status"] in {"passed", "failed"}
    assert report["unauthorized_retrieval_failures"] == 0
    empty = run_evaluation(settings, scenarios_path=None)
    assert empty["authorization_checks"] > 0


def test_conflicting_catalog_and_database_identities_are_rejected(
    settings: Settings, library: Path, tmp_path: Path
) -> None:
    target = library / "conflict-id.md"
    target.write_text("# Conflict\n\nConflict phrase CONFLICT-ID-1.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    catalog = tmp_path / "catalog.json"
    catalog.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "source_id": "other-conflict",
                        "title": "Other",
                        "indexing_permitted": True,
                        "match": {"relative_path": "conflict-id.md"},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    configured = Settings(**{**settings.__dict__, "catalog_path": catalog})
    with pytest.raises(Exception, match="Conflicting source identities"):
        ingest_path(configured, target, collection="test")


def test_unchanged_fast_path_does_not_restore_superseded_edition(
    settings: Settings, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = library / "fast-path.md"
    target.write_text("# Fast\n\nFast path phrase FAST-PATH-1.\n", encoding="utf-8")
    first = ingest_path(settings, target, collection="test")
    target.write_text("# Fast\n\nFast path phrase FAST-PATH-2.\n", encoding="utf-8")
    second = ingest_path(settings, target, collection="test")
    assert second["source_version_id"] != first["source_version_id"]
    target.write_text("# Fast\n\nFast path phrase FAST-PATH-1.\n", encoding="utf-8")
    original_lookup = __import__("knowledge_hub.ingestion", fromlist=["_compatible_lookup"])._compatible_lookup

    def stale_lookup(conn, source_id, digest):
        row = original_lookup(conn, source_id, digest)
        if row and row.get("source_version_id") == first["source_version_id"]:
            row = dict(row)
            row["is_current"] = True
            row["status"] = "indexed"
        return row

    monkeypatch.setattr("knowledge_hub.ingestion._compatible_lookup", stale_lookup)
    set_external_disclosure(settings, first["source_id"], permitted=True, confirm=True)
    restored = ingest_path(settings, target, collection="test")
    current = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    current_ids = [item["source_version_id"] for item in current["versions"] if item["is_current"]]
    assert current_ids == [restored["source_version_id"]]
    assert restored.get("skipped") is not True or restored["source_version_id"] == first["source_version_id"]
    assert current["external_disclosure_permitted"] is False
    assert search(settings, "FAST-PATH-1", operator=True)["results"]


def test_schema_v6_migration_failure_rolls_back(settings: Settings) -> None:
    upgrade, dbname, super_dsn = _make_upgrade_db(settings, "kh_v6f_")
    try:
        migrate(upgrade, through=6)
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            conn.execute("DROP INDEX IF EXISTS source_versions_one_current_uidx")
            _seed_legacy_source(
                conn,
                "legacy-rollback",
                [
                    ("legacy-rollback:aaa:extract-3", "indexed", True),
                    ("legacy-rollback:bbb:extract-3", "indexed", True),
                ],
            )
            conn.commit()
        with pytest.raises(Exception, match="unique current version"):
            migrate(upgrade)
        assert _schema_version(upgrade) == 6
        with psycopg.connect(upgrade.migrator_dsn) as conn:
            passages = conn.execute(
                "SELECT count(*) FROM passages WHERE source_id = 'legacy-rollback'"
            ).fetchone()[0]
        assert passages == 2
    finally:
        _drop_upgrade_db(dbname, super_dsn)
