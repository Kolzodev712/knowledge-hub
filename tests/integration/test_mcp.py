from __future__ import annotations

from pathlib import Path

import pytest
from mcp import Client

from knowledge_hub.config import Settings
from knowledge_hub.ingestion import ingest_path
from knowledge_hub.mcp_server import mcp
from knowledge_hub.sources import register_source
from knowledge_hub.collections import assign_source

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def client(settings: Settings):
    async with Client(mcp, raise_exceptions=True) as connected:
        yield connected


@pytest.mark.anyio
async def test_mcp_lists_read_only_tools(client: Client) -> None:
    listing = await client.list_tools()
    names = {tool.name for tool in listing.tools}
    assert names == {
        "knowledge_search",
        "knowledge_read",
        "knowledge_collections",
        "knowledge_sources",
        "knowledge_source_info",
        "knowledge_status",
    }


@pytest.mark.anyio
async def test_mcp_search_and_read(client: Client, settings: Settings, library: Path) -> None:
    register_source(
        settings,
        {
            "source_id": "synthetic-mcp",
            "title": "Synthetic MCP source",
            "source_type": "document",
            "disclosure_policy": "LOCAL_ONLY",
        },
    )
    assign_source(settings, "test", "synthetic-mcp")
    target = library / "mcp.md"
    target.write_text((FIXTURES / "sync.md").read_text(encoding="utf-8") + "\n\nMCP marker MCP-PIPE-1.\n", encoding="utf-8")
    ingest_path(settings, target, source_id="synthetic-mcp", collection="test")
    result = await client.call_tool("knowledge_search", {"query": "tokio::select!", "limit": 4})
    assert result.is_error is False
    payload = result.structured_content or {}
    assert payload.get("results")
    passage_id = payload["results"][0]["passage_id"]
    read = await client.call_tool("knowledge_read", {"passage_id": passage_id, "context_before": 1, "context_after": 1})
    assert read.is_error is False
    payload = read.structured_content or {}
    assert payload.get("untrusted") is True
    assert payload.get("content")
    assert "reference" not in payload


@pytest.mark.anyio
async def test_mcp_rejects_invalid_limit(client: Client) -> None:
    result = await client.call_tool("knowledge_search", {"query": "mutex", "limit": 99})
    assert result.is_error is True


@pytest.mark.anyio
async def test_mcp_discovery_pagination_is_bounded(client: Client) -> None:
    result = await client.call_tool("knowledge_collections", {"limit": 1, "offset": 0})
    assert result.is_error is False
    payload = result.structured_content or {}
    assert payload["pagination"]["limit"] == 1
    assert len(payload.get("collections") or []) <= 1
    rejected = await client.call_tool("knowledge_collections", {"limit": 101})
    assert rejected.is_error is True
    sources = await client.call_tool("knowledge_sources", {"limit": 1, "offset": 0})
    assert sources.is_error is False
    source_payload = sources.structured_content or {}
    assert source_payload["pagination"]["limit"] == 1
    assert len(source_payload.get("sources") or []) <= 1


@pytest.mark.anyio
async def test_mcp_collections_are_scoped(client: Client) -> None:
    result = await client.call_tool("knowledge_collections", {})
    assert result.is_error is False
    payload = result.structured_content or {}
    ids = {item["collection_id"] for item in payload.get("collections") or []}
    assert "test" in ids
    assert "legacy-import" not in ids
