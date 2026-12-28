from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest

from knowledge_hub.collections import CollectionError, create_collection
from knowledge_hub.config import Settings
from knowledge_hub.ingestion import IngestionError, ingest_path, ingest_tree
from knowledge_hub.lifecycle import reactivate_source, retire_source
from knowledge_hub.retrieval import search
from knowledge_hub.sources import get_source, register_source


def _counts(settings: Settings) -> dict[str, int]:
    with psycopg.connect(settings.migrator_dsn) as conn:
        return {
            "sources": conn.execute("SELECT count(*) FROM sources").fetchone()[0],
            "versions": conn.execute("SELECT count(*) FROM source_versions").fetchone()[0],
            "passages": conn.execute("SELECT count(*) FROM passages").fetchone()[0],
            "memberships": conn.execute("SELECT count(*) FROM collection_sources").fetchone()[0],
            "runs": conn.execute("SELECT count(*) FROM ingestion_runs").fetchone()[0],
            "documents": conn.execute("SELECT count(*) FROM documents").fetchone()[0],
        }


def test_dry_run_tree_and_force_are_immutable(settings: Settings, library: Path) -> None:
    folder = library / "dry-tree"
    folder.mkdir(exist_ok=True)
    target = folder / "one.md"
    target.write_text("# Dry tree\n\nDry tree phrase DRY-TREE-1.\n", encoding="utf-8")
    before = _counts(settings)
    preview = ingest_tree(settings, folder, collection="test", dry_run=True)
    assert preview["dry_run"] is True
    assert _counts(settings) == before
    ingest_path(settings, target, collection="test")
    mid = _counts(settings)
    ingest_path(settings, target, collection="test", dry_run=True, force=True)
    assert _counts(settings) == mid


def test_missing_collection_leaves_no_orphans(settings: Settings, library: Path) -> None:
    target = library / "missing-col.md"
    target.write_text("# Missing\n\nMissing collection phrase MISS-COL-1.\n", encoding="utf-8")
    before = _counts(settings)
    with pytest.raises(CollectionError):
        ingest_path(settings, target, collection="does-not-exist")
    assert _counts(settings) == before
    assert search(settings, "MISS-COL-1", operator=True)["results"] == []


def test_failed_segmentation_preserves_previous(settings: Settings, library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = library / "segment-fail.md"
    target.write_text("# Segment\n\nSegment phrase SEG-KEEP-1.\n", encoding="utf-8")
    first = ingest_path(settings, target, collection="test")
    target.write_text("# Segment\n\nChanged phrase SEG-KEEP-2.\n", encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise ValueError("segmentation failed")

    monkeypatch.setattr("knowledge_hub.ingestion.segment_extraction", boom)
    with pytest.raises(Exception):
        ingest_path(settings, target, collection="test")
    source = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    current = [item for item in source["versions"] if item["is_current"]]
    assert len(current) == 1
    assert current[0]["source_version_id"] == first["source_version_id"]
    assert search(settings, "SEG-KEEP-1", operator=True)["results"]


def test_failed_passage_insert_rolls_back(settings: Settings, library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = library / "insert-fail.md"
    target.write_text("# Insert\n\nInsert phrase INS-KEEP-1.\n", encoding="utf-8")
    first = ingest_path(settings, target, collection="test")
    target.write_text("# Insert\n\nChanged phrase INS-KEEP-2.\n", encoding="utf-8")
    original = __import__("knowledge_hub.ingestion", fromlist=["execute"]).execute

    def flaky(conn, sql, params=()):
        if "INSERT INTO passages" in sql:
            raise RuntimeError("passage insert failed")
        return original(conn, sql, params)

    monkeypatch.setattr("knowledge_hub.ingestion.execute", flaky)
    with pytest.raises(RuntimeError, match="passage insert failed"):
        ingest_path(settings, target, collection="test")
    source = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    current = [item for item in source["versions"] if item["is_current"]]
    assert current[0]["source_version_id"] == first["source_version_id"]
    assert search(settings, "INS-KEEP-1", operator=True)["results"]
    assert search(settings, "INS-KEEP-2", operator=True)["results"] == []


def test_concurrent_ingest_of_the_same_source(settings: Settings, library: Path) -> None:
    target = library / "concurrent.md"
    target.write_text("# Concurrent\n\nConcurrent phrase CONCUR-1.\n", encoding="utf-8")

    def run() -> dict:
        return ingest_path(settings, target, collection="test")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    ids = {item["source_id"] for item in results}
    assert len(ids) == 1
    source = get_source(settings, results[0]["source_id"], dsn=settings.ingest_dsn)
    current = [item for item in source["versions"] if item.get("is_current")]
    assert len(current) == 1


def test_retired_source_cannot_be_reingested(settings: Settings, library: Path) -> None:
    target = library / "retired-ingest.md"
    target.write_text("# Retired\n\nRetired phrase RETIRE-INGEST-1.\n", encoding="utf-8")
    result = ingest_path(settings, target, collection="test")
    retire_source(settings, result["source_id"], confirm=True)
    with pytest.raises(IngestionError, match="reactivation"):
        ingest_path(settings, target, source_id=result["source_id"], collection="test")
    reactivate_source(settings, result["source_id"], confirm=True)
    with pytest.raises(IngestionError, match="retired"):
        reactivate_source(settings, result["source_id"], confirm=True)
    source = get_source(settings, result["source_id"], dsn=settings.ingest_dsn)
    current = [item for item in source["versions"] if item.get("is_current")]
    assert len(current) == 1


def test_revert_restores_previous_version(settings: Settings, library: Path) -> None:
    target = library / "revert.md"
    target.write_text("# Revert\n\nOriginal phrase REVERT-OLD-1.\n", encoding="utf-8")
    first = ingest_path(settings, target, collection="test")
    target.write_text("# Revert\n\nReplacement phrase REVERT-NEW-1.\n", encoding="utf-8")
    second = ingest_path(settings, target, collection="test")
    assert second["source_version_id"] != first["source_version_id"]
    target.write_text("# Revert\n\nOriginal phrase REVERT-OLD-1.\n", encoding="utf-8")
    restored = ingest_path(settings, target, collection="test")
    source = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    current = [item for item in source["versions"] if item.get("is_current")]
    assert len(current) == 1
    assert current[0]["source_version_id"] == first["source_version_id"]
    assert restored["source_version_id"] == first["source_version_id"]
    found = search(settings, "REVERT-OLD-1", current_only=True, operator=True)
    assert found["results"]


def test_path_substitution_revokes_external_approval(settings: Settings, library: Path) -> None:
    target = library / "subst.md"
    target.write_text("# Subst\n\nApproved phrase SUBST-OLD-1.\n", encoding="utf-8")
    first = ingest_path(settings, target, collection="test")
    from knowledge_hub.ingestion import set_external_disclosure

    set_external_disclosure(settings, first["source_id"], permitted=True, confirm=True)
    target.write_text("# Subst\n\nReplacement phrase SUBST-NEW-1.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    source = get_source(settings, first["source_id"], dsn=settings.ingest_dsn)
    assert source["external_disclosure_permitted"] is False
