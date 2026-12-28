"""Repeatable synthetic retrieval evaluation."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from knowledge_hub.access import parse_client_profile
from knowledge_hub.config import CHECKOUT_ROOT, Settings
from knowledge_hub.retrieval import RetrievalError, read_passage, search


def default_scenarios_path() -> Path:
    if CHECKOUT_ROOT is not None:
        return CHECKOUT_ROOT / "evaluations" / "scenarios.json"
    raise FileNotFoundError("Evaluation scenarios are available from a source checkout")


def _demo_available(settings: Settings) -> bool:
    try:
        found = search(settings, "BAY-LOCK-17", collections=["demo"], operator=True)
    except Exception:  # noqa: BLE001
        return False
    return bool(found.get("results"))


def _authorization_checks(settings: Settings) -> dict[str, Any]:
    if not _demo_available(settings):
        return {
            "authorization_checks": 0,
            "unauthorized_retrieval_failures": 0,
            "authorization_status": "unavailable",
            "checks": [],
        }
    operator_hits = search(settings, "BAY-LOCK-17", collections=["demo"], operator=True)["results"]
    passage_id = operator_hits[0]["passage_id"]
    local = parse_client_profile(
        {
            "client_id": "eval-local",
            "allowed_collections": ["demo"],
            "local_inference": True,
            "external_model_disclosure": False,
            "permitted_disclosure": ["LOCAL_ONLY"],
        }
    )
    remote = parse_client_profile(
        {
            "client_id": "eval-remote",
            "allowed_collections": ["demo"],
            "local_inference": False,
            "external_model_disclosure": True,
            "permitted_disclosure": ["APPROVED_REMOTE_CONTEXT"],
        }
    )
    restricted = parse_client_profile(
        {
            "client_id": "eval-restricted",
            "allowed_collections": ["demo"],
            "local_inference": True,
            "external_model_disclosure": False,
            "permitted_disclosure": ["APPROVED_REMOTE_CONTEXT"],
        }
    )
    checks: list[dict[str, Any]] = []

    def record(name: str, passed: bool, detail: str) -> None:
        checks.append({"id": name, "passed": passed, "detail": detail})

    local_search = search(settings, "BAY-LOCK-17", collections=["demo"], client=local)
    record("local-positive-search", bool(local_search["results"]), "authorized local search should retrieve LOCAL_ONLY content")
    try:
        local_read = read_passage(settings, passage_id, client=local)
        record("local-positive-read", "BAY-LOCK-17" in (local_read.get("content") or ""), "authorized local read should return evidence")
    except RetrievalError:
        record("local-positive-read", False, "authorized local read was denied")

    remote_search = search(settings, "BAY-LOCK-17", collections=["demo"], client=remote)
    record("remote-negative-search", remote_search["results"] == [], "unapproved external search must return no hits")
    remote_denied = False
    try:
        read_passage(settings, passage_id, client=remote)
    except RetrievalError as exc:
        remote_denied = "not found" in str(exc).lower()
    record("remote-negative-read", remote_denied, "unapproved external passage read must be denied")

    restricted_search = search(settings, "BAY-LOCK-17", collections=["demo"], client=restricted)
    record(
        "restricted-disclosure-search",
        restricted_search["results"] == [],
        "permitted_disclosure must hide LOCAL_ONLY documents from a restricted local client",
    )
    restricted_denied = False
    try:
        read_passage(settings, passage_id, client=restricted)
    except RetrievalError as exc:
        restricted_denied = "not found" in str(exc).lower()
    record("restricted-disclosure-read", restricted_denied, "restricted passage read must be denied")

    failures = sum(1 for item in checks if not item["passed"])
    return {
        "authorization_checks": len(checks),
        "unauthorized_retrieval_failures": failures,
        "authorization_status": "passed" if failures == 0 else "failed",
        "checks": checks,
    }


def run_evaluation(settings: Settings, scenarios_path: Path | None = None) -> dict[str, Any]:
    path = scenarios_path or default_scenarios_path()
    payload = json.loads(path.read_text(encoding="utf-8"))
    results = []
    source_hits = 0
    source_relevant = 0
    evidence_hits = 0
    evidence_relevant = 0
    retrieved = 0
    citation_ok = 0
    version_ok = 0
    read_failures = 0
    reciprocal = 0.0
    duplicates = 0
    returned_chars = 0
    latencies: list[float] = []
    for scenario in payload["scenarios"]:
        started = time.perf_counter()
        found = search(
            settings,
            scenario["query"],
            collections=[scenario["collection"]] if scenario.get("collection") else None,
            limit=int(scenario.get("k") or 6),
            operator=True,
        )
        elapsed_ms = (time.perf_counter() - started) * 1000
        latencies.append(elapsed_ms)
        passages = found["results"]
        ids = [item["passage_id"] for item in passages]
        duplicates += len(ids) - len(set(ids))
        returned_chars += int(found.get("returned_chars") or 0)
        expected_marker = scenario.get("expected_marker")
        expected_source = scenario.get("expected_source_title")
        expected_version = scenario.get("expected_version_status") or "indexed"
        rank = None
        source_matches = 0
        evidence_matches = 0
        scenario_read_failures = 0
        scenario_citation_failures = 0
        scenario_version_failures = 0
        for index, item in enumerate(passages, start=1):
            source_ok = expected_source is None or expected_source in (item.get("source_title") or "")
            if source_ok:
                source_matches += 1
            content = ""
            citation = item.get("citation") or {}
            version_status = item.get("version_status")
            read_ok = False
            try:
                payload_read = read_passage(settings, item["passage_id"], operator=True)
                content = payload_read.get("content") or ""
                citation = payload_read.get("citation") or citation
                version_status = payload_read.get("version_status") or version_status
                read_ok = True
            except (RetrievalError, Exception) as exc:  # noqa: BLE001
                scenario_read_failures += 1
                read_failures += 1
                content = ""
                item = {**item, "read_error": str(exc)}
            marker_ok = bool(read_ok) and (expected_marker is None or expected_marker in content)
            if source_ok and marker_ok:
                evidence_matches += 1
            citation_valid = bool(citation.get("source_id") and citation.get("source_version_id") and citation.get("text"))
            if citation_valid:
                citation_ok += 1
            else:
                scenario_citation_failures += 1
            if version_status == expected_version and (expected_version != "indexed" or item.get("is_current") is not False):
                version_ok += 1
            else:
                scenario_version_failures += 1
            if rank is None and source_ok and marker_ok:
                rank = index
        source_relevant += source_matches
        evidence_relevant += evidence_matches
        retrieved += len(passages)
        source_hit = any(
            expected_source is None or expected_source in (item.get("source_title") or "")
            for item in passages
        ) if expected_source else bool(passages)
        if source_hit:
            source_hits += 1
        if rank is not None:
            evidence_hits += 1
            reciprocal += 1.0 / rank
        results.append(
            {
                "id": scenario["id"],
                "query": scenario["query"],
                "source_hit": source_hit,
                "evidence_hit": rank is not None,
                "rank": rank,
                "result_count": len(passages),
                "read_failures": scenario_read_failures,
                "citation_failures": scenario_citation_failures,
                "version_failures": scenario_version_failures,
                "latency_ms": round(elapsed_ms, 3),
            }
        )
    total = len(results) or 1
    retrieved_safe = max(retrieved, 1)
    authorization = _authorization_checks(settings)
    retrieval_failed = sum(1 for item in results if not item["evidence_hit"])
    if authorization["authorization_checks"] == 0:
        evaluation_status = "unavailable"
    elif retrieval_failed or authorization["unauthorized_retrieval_failures"] or read_failures:
        evaluation_status = "failed"
    else:
        evaluation_status = "passed"
    return {
        "scenarios": results,
        "source_hit_rate": source_hits / total,
        "source_precision": source_relevant / retrieved_safe,
        "passage_evidence_hit_rate": evidence_hits / total,
        "evidence_precision": evidence_relevant / retrieved_safe,
        "citation_correctness": citation_ok / retrieved_safe,
        "version_correctness": version_ok / retrieved_safe,
        "authorization_checks": authorization["authorization_checks"],
        "unauthorized_retrieval_failures": authorization["unauthorized_retrieval_failures"],
        "authorization_status": authorization["authorization_status"],
        "authorization": authorization["checks"],
        "evaluation_status": evaluation_status,
        "failed_passage_reads": read_failures,
        "mrr": reciprocal / total,
        "duplicate_result_rate": duplicates / retrieved_safe,
        "returned_chars": returned_chars,
        "mean_latency_ms": round(sum(latencies) / total, 3),
        "recall_at_k": evidence_hits / total,
        "precision_at_k": source_relevant / retrieved_safe,
        "failed": retrieval_failed,
        "limitations": [
            "Scores apply only to the synthetic demonstration corpus used for this run.",
            "These measurements are not a private-library evaluation.",
            "A result from the expected document with an incorrect passage fails the evidence check.",
            "Authorization checks are unavailable unless the synthetic demonstration collection is indexed.",
        ],
    }
