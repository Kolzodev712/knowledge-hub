from __future__ import annotations

import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from knowledge_hub.config import Settings
from knowledge_hub.ingestion import ingest_path
from knowledge_hub.mcp_server import _run_authenticated_http


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _start_http(settings: Settings, port: int) -> None:
    secured = Settings(
        **{
            **settings.__dict__,
            "mcp_token": "test-token-16chars",
            "mcp_host": "127.0.0.1",
            "mcp_port": port,
        }
    )

    def run() -> None:
        _run_authenticated_http(secured, "127.0.0.1", port)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    deadline = time.time() + 8
    last_error = None
    while time.time() < deadline:
        try:
            urlopen(f"http://127.0.0.1:{port}/mcp", timeout=0.5)
            return
        except HTTPError:
            return
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            time.sleep(0.1)
    raise AssertionError(f"HTTP server did not start: {last_error}")


def test_unauthenticated_http_is_rejected(settings: Settings) -> None:
    port = _free_port()
    _start_http(settings, port)
    with pytest.raises(HTTPError) as unauth:
        urlopen(Request(f"http://127.0.0.1:{port}/mcp", method="POST", data=b"{}"), timeout=2)
    assert unauth.value.code == 401

    bad_origin = Request(
        f"http://127.0.0.1:{port}/mcp",
        method="POST",
        data=b"{}",
        headers={"Authorization": "Bearer test-token-16chars", "Origin": "http://evil.example"},
    )
    with pytest.raises(HTTPError) as origin:
        urlopen(bad_origin, timeout=2)
    assert origin.value.code == 403

    bad_host = Request(
        f"http://127.0.0.1:{port}/mcp",
        method="POST",
        data=b"{}",
        headers={"Authorization": "Bearer test-token-16chars", "Host": "evil.example"},
    )
    with pytest.raises(HTTPError) as host:
        urlopen(bad_host, timeout=2)
    assert host.value.code in {400, 403, 421}

    wrong = Request(
        f"http://127.0.0.1:{port}/mcp",
        method="POST",
        data=b"{}",
        headers={"Authorization": "Bearer wrong-token-16ch"},
    )
    with pytest.raises(HTTPError) as token:
        urlopen(wrong, timeout=2)
    assert token.value.code == 401


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_stdio_subprocess_session(settings: Settings, library: Path) -> None:
    target = library / "stdio.md"
    target.write_text("# Stdio\n\nStdio session phrase STDIO-OK-1.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    env = os.environ.copy()
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "knowledge_hub", "serve", "--transport", "stdio"],
        env=env,
    )
    async with Client(params) as client:
        listing = await client.list_tools()
        names = {tool.name for tool in listing.tools}
        assert "knowledge_search" in names
        result = await client.call_tool("knowledge_search", {"query": "STDIO-OK-1", "limit": 3})
        assert result.is_error is False
        payload = result.structured_content or {}
        assert payload.get("results")
        collections = await client.call_tool("knowledge_collections", {})
        assert collections.is_error is False
        status = await client.call_tool("knowledge_status", {})
        assert status.is_error is False
        sources = await client.call_tool("knowledge_sources", {})
        assert sources.is_error is False
        source_id = ((sources.structured_content or {}).get("sources") or [{}])[0].get("source_id")
        if source_id:
            info = await client.call_tool("knowledge_source_info", {"source_id": source_id})
            assert info.is_error is False
        payload = result.structured_content or {}
        read = await client.call_tool("knowledge_read", {"passage_id": payload["results"][0]["passage_id"]})
        assert read.is_error is False


@pytest.mark.anyio
async def test_authenticated_http_mcp_session(settings: Settings, library: Path) -> None:
    from mcp.client.oauth._bearer import BearerAuth

    target = library / "http.md"
    target.write_text("# HTTP\n\nHTTP session phrase HTTP-OK-1.\n", encoding="utf-8")
    ingest_path(settings, target, collection="test")
    port = _free_port()
    _start_http(settings, port)
    async with Client(f"http://127.0.0.1:{port}/mcp", auth=BearerAuth("test-token-16chars")) as client:
        listing = await client.list_tools()
        names = {tool.name for tool in listing.tools}
        assert "knowledge_search" in names
        collections = await client.call_tool("knowledge_collections", {})
        assert collections.is_error is False
        result = await client.call_tool("knowledge_search", {"query": "HTTP-OK-1", "limit": 3})
        assert result.is_error is False
        payload = result.structured_content or {}
        assert payload.get("results")
        passage_id = payload["results"][0]["passage_id"]
        read = await client.call_tool("knowledge_read", {"passage_id": passage_id})
        assert read.is_error is False
        sources = await client.call_tool("knowledge_sources", {})
        assert sources.is_error is False
        status = await client.call_tool("knowledge_status", {})
        assert status.is_error is False
        denied = await client.call_tool("knowledge_read", {"passage_id": "missing-passage"})
        assert denied.is_error is True
