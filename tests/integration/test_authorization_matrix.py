from __future__ import annotations

import json
from pathlib import Path

import pytest
from mcp import Client

from knowledge_hub.access import parse_client_profile, resolve_client
from knowledge_hub.collections import create_collection
from knowledge_hub.config import Settings
from knowledge_hub.ingestion import ingest_path, set_external_disclosure
from knowledge_hub.lifecycle import retire_source
from knowledge_hub.mcp_server import mcp
from knowledge_hub.retrieval import RetrievalError, read_passage, search
from knowledge_hub.sources import register_source
from knowledge_hub.status import knowledge_status


def _profile(**kwargs):
    payload = {
        "client_id": kwargs.pop("client_id", "matrix-client"),
        "allowed_collections": kwargs.pop("allowed_collections", ["test"]),
        "external_model_disclosure": kwargs.pop("external_model_disclosure", False),
        "local_inference": kwargs.pop("local_inference", True),
        "allow_export": False,
    }
    payload.update(kwargs)
    return parse_client_profile(payload)


def test_authorization_matrix_search_and_read(settings: Settings, library: Path) -> None:
    create_collection(settings, "private-b", title="Private B")
    local_doc = library / "local-only.md"
    local_doc.write_text("# Local\n\nLocal-only phrase AUTH-LOCAL-1.\n", encoding="utf-8")
    local = ingest_path(settings, local_doc, collection="test")

    remote_doc = library / "remote-ok.md"
    remote_doc.write_text("# Remote\n\nApproved remote phrase AUTH-REMOTE-1.\n", encoding="utf-8")
    remote = ingest_path(settings, remote_doc, collection="test")
    set_external_disclosure(settings, remote["source_id"], permitted=True, confirm=True)

    denied_doc = library / "remote-denied.md"
    denied_doc.write_text("# Denied remote\n\nDenied remote phrase AUTH-DENIED-1.\n", encoding="utf-8")
    denied = ingest_path(settings, denied_doc, collection="test")
    register_source(
        settings,
        {
            "source_id": denied["source_id"],
            "title": "Denied remote",
            "disclosure_policy": "APPROVED_REMOTE_CONTEXT",
            "external_disclosure_permitted": False,
        },
    )

    restricted_doc = library / "restricted-auth.md"
    restricted_doc.write_text("# Restricted\n\nRestricted phrase AUTH-RESTRICT-1.\n", encoding="utf-8")
    restricted = ingest_path(settings, restricted_doc, collection="test")
    register_source(
        settings,
        {
            "source_id": restricted["source_id"],
            "title": "Restricted",
            "disclosure_policy": "RESTRICTED",
        },
    )

    unassigned = library / "unassigned.md"
    unassigned.write_text("# Unassigned\n\nUnassigned phrase AUTH-UNASSIGNED-1.\n", encoding="utf-8")
    ingest_path(settings, unassigned)

    shared = library / "shared-auth.md"
    shared.write_text("# Shared\n\nShared membership phrase AUTH-SHARED-1.\n", encoding="utf-8")
    shared_result = ingest_path(settings, shared, collection="test")
    ingest_path(settings, shared, collection="private-b")

    unknown = resolve_client(settings, client_id="no-such-client")
    local_client = _profile(client_id="local-reader")
    remote_client = _profile(client_id="remote-reader", local_inference=False, external_model_disclosure=True)
    none_client = _profile(client_id="no-infer", local_inference=False, external_model_disclosure=False)

    assert search(settings, "AUTH-LOCAL-1", client=unknown)["results"] == []
    assert search(settings, "AUTH-LOCAL-1", client=none_client)["results"] == []
    assert search(settings, "AUTH-LOCAL-1", client=local_client)["results"]
    assert search(settings, "AUTH-LOCAL-1", client=remote_client)["results"] == []
    assert search(settings, "AUTH-REMOTE-1", client=remote_client)["results"]
    assert search(settings, "AUTH-DENIED-1", client=remote_client)["results"] == []
    assert search(settings, "AUTH-RESTRICT-1", client=local_client)["results"] == []
    assert search(settings, "AUTH-UNASSIGNED-1", client=local_client)["results"] == []
    assert search(settings, "AUTH-SHARED-1", collections=["private-b"], client=local_client)["results"] == []
    found = search(settings, "AUTH-SHARED-1", client=local_client)
    assert found["results"]
    passage_id = found["results"][0]["passage_id"]
    read = read_passage(settings, passage_id, client=local_client)
    blob = json.dumps(read)
    assert "private-b" not in blob
    with pytest.raises(RetrievalError, match="not found"):
        read_passage(settings, passage_id, client=unknown)

    local_passage = search(settings, "AUTH-LOCAL-1", client=local_client)["results"][0]["passage_id"]
    retire_source(settings, local["source_id"], confirm=True)
    assert search(settings, "AUTH-LOCAL-1", client=local_client)["results"] == []
    with pytest.raises(RetrievalError, match="not found"):
        read_passage(settings, local_passage, client=local_client)

    status = knowledge_status(settings, client=local_client)
    assert "private-b" not in status["collections"]
    assert status["passage_count"] >= 1


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_mcp_tools_apply_the_same_visibility_rules(settings: Settings, library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = library / "mcp-matrix.md"
    target.write_text("# MCP matrix\n\nMCP matrix phrase AUTH-MCP-1.\n", encoding="utf-8")
    result = ingest_path(settings, target, collection="test")
    found = search(settings, "AUTH-MCP-1", operator=True)
    passage_id = found["results"][0]["passage_id"]

    monkeypatch.setenv("KNOWLEDGE_CLIENT_ID", "missing-mcp-client")
    async with Client(mcp, raise_exceptions=True) as client:
        search_result = await client.call_tool("knowledge_search", {"query": "AUTH-MCP-1"})
        assert (search_result.structured_content or {}).get("results") == []
        read_result = await client.call_tool("knowledge_read", {"passage_id": passage_id})
        assert read_result.is_error is True
        sources = await client.call_tool("knowledge_sources", {})
        assert (sources.structured_content or {}).get("sources") == []
        info = await client.call_tool("knowledge_source_info", {"source_id": result["source_id"]})
        assert info.is_error is True
        collections = await client.call_tool("knowledge_collections", {})
        assert (collections.structured_content or {}).get("collections") == []
        status = await client.call_tool("knowledge_status", {})
        payload = status.structured_content or {}
        assert payload.get("indexed_sources") == 0

    monkeypatch.setenv("KNOWLEDGE_CLIENT_ID", "test-no-inference")
    async with Client(mcp, raise_exceptions=True) as client:
        search_result = await client.call_tool("knowledge_search", {"query": "AUTH-MCP-1"})
        assert (search_result.structured_content or {}).get("results") == []
        collections = await client.call_tool("knowledge_collections", {})
        assert (collections.structured_content or {}).get("collections") == []
