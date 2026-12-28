from pathlib import Path
from shutil import copy2

from knowledge_hub.collections import create_collection
from knowledge_hub.config import REPO_ROOT, Settings
from knowledge_hub.evaluation import run_evaluation
from knowledge_hub.ingestion import ingest_tree


def test_synthetic_evaluation_runs(settings: Settings, library: Path) -> None:
    demo_lib = library / "demo-eval"
    demo_lib.mkdir(exist_ok=True)
    for item in (REPO_ROOT / "demo").glob("*.md"):
        copy2(item, demo_lib / item.name)
    try:
        create_collection(settings, "demo", title="Demo")
    except Exception as exc:
        if "already exists" not in str(exc):
            raise
    ingest_tree(settings, demo_lib, collection="demo")
    report = run_evaluation(settings)
    failed = [item for item in report["scenarios"] if not item["evidence_hit"]]
    assert failed == [], failed
    assert report["passage_evidence_hit_rate"] == 1
    assert report["source_hit_rate"] == 1
    assert report["failed_passage_reads"] == 0
    assert report["duplicate_result_rate"] == 0
    assert report["authorization_checks"] > 0
    assert report["unauthorized_retrieval_failures"] == 0
    assert report["evaluation_status"] == "passed"
    from knowledge_hub.retrieval import search

    isolated = search(settings, "BAY-LOCK-17", collections=["test"], operator=True)
    assert all(item["source_title"] != "operating procedure" for item in isolated["results"])
    hidden = search(settings, "BAY-LOCK-17", collections=["missing-collection"], operator=True)
    assert hidden["results"] == []
