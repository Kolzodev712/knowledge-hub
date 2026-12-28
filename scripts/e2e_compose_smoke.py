#!/usr/bin/env python3
"""Disposable Compose installation smoke test with synthetic demonstration documents."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return str(sock.getsockname()[1])


def _run(command: list[str], *, env: dict[str, str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(command, check=False, capture_output=True, text=True, env=env, cwd=cwd or ROOT)
    if completed.returncode != 0:
        raise RuntimeError(completed.stdout + completed.stderr)
    return completed


def main() -> int:
    project = f"kh-e2e-{uuid.uuid4().hex[:8]}"
    pg_port = _free_port()
    http_port = _free_port()
    token = "e2e-token-16chars"
    work = Path(tempfile.mkdtemp(prefix="kh-e2e-"))
    overlay = work / "compose.e2e.yml"
    overlay.write_text(
        "\n".join(
            [
                "services:",
                "  postgres:",
                "    ports:",
                f'      - "127.0.0.1:{pg_port}:5432"',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    http_overlay = work / "compose.e2e-http.yml"
    http_overlay.write_text(
        "\n".join(
            [
                "services:",
                "  knowledge-hub:",
                "    ports: !override",
                f'      - "127.0.0.1:{http_port}:8765"',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env.update(
        {
            "POSTGRES_PASSWORD": "e2e-super",
            "KNOWLEDGE_MIGRATOR_PASSWORD": "e2e-migrator",
            "KNOWLEDGE_INGEST_PASSWORD": "e2e-ingest",
            "KNOWLEDGE_RETRIEVE_PASSWORD": "e2e-retrieve",
            "KNOWLEDGE_MCP_TOKEN": token,
            "COMPOSE_PROJECT_NAME": project,
        }
    )
    compose = [
        "docker",
        "compose",
        "-p",
        project,
        "-f",
        str(ROOT / "compose.yml"),
        "-f",
        str(overlay),
    ]
    try:
        _run(compose + ["up", "-d", "postgres"], env=env)
        deadline = time.time() + 60
        ready = False
        while time.time() < deadline:
            ping = subprocess.run(
                compose + ["exec", "-T", "postgres", "pg_isready", "-U", "postgres", "-d", "knowledge_hub"],
                check=False,
                capture_output=True,
                text=True,
                env=env,
            )
            if ping.returncode == 0:
                ready = True
                break
            time.sleep(1)
        if not ready:
            raise RuntimeError("Compose PostgreSQL did not become ready")
        roles = subprocess.run(
            compose
            + [
                "exec",
                "-T",
                "postgres",
                "psql",
                "-U",
                "postgres",
                "-d",
                "knowledge_hub",
                "-c",
                "SELECT rolname FROM pg_roles WHERE rolname LIKE 'kh_%' ORDER BY rolname",
            ],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        if roles.returncode != 0 or "kh_retrieve" not in roles.stdout:
            raise RuntimeError("Bootstrap roles were not created: " + roles.stdout + roles.stderr)

        wheels = sorted((ROOT / "dist").glob("*.whl"))
        if not wheels:
            _run([sys.executable, "-m", "build"], env=env, cwd=ROOT)
            wheels = sorted((ROOT / "dist").glob("*.whl"))
        env_dir = work / "venv"
        venv.EnvBuilder(with_pip=True).create(env_dir)
        python = env_dir / "bin" / "python"
        cli = env_dir / "bin" / "knowledge-hub"
        _run([str(python), "-m", "pip", "install", str(wheels[-1])], env=env, cwd=work)

        library = work / "library"
        library.mkdir()
        for item in (ROOT / "demo").glob("*.md"):
            shutil.copy2(item, library / item.name)
        clients = work / "clients.json"
        example = json.loads((ROOT / "integrations" / "cursor" / "clients.example.json").read_text(encoding="utf-8"))
        clients.write_text(json.dumps(example, indent=2) + "\n", encoding="utf-8")
        client_id = "example-remote"
        runtime = {
            "PATH": os.environ.get("PATH", ""),
            "KNOWLEDGE_SKIP_DOTENV": "true",
            "KNOWLEDGE_LIBRARY_PATH": str(library),
            "KNOWLEDGE_REQUIRE_LIBRARY": "true",
            "KNOWLEDGE_MIGRATOR_DSN": f"postgresql://kh_migrator:e2e-migrator@127.0.0.1:{pg_port}/knowledge_hub",
            "KNOWLEDGE_INGEST_DSN": f"postgresql://kh_ingest:e2e-ingest@127.0.0.1:{pg_port}/knowledge_hub",
            "KNOWLEDGE_RETRIEVE_DSN": f"postgresql://kh_retrieve:e2e-retrieve@127.0.0.1:{pg_port}/knowledge_hub",
            "KNOWLEDGE_CLIENTS_PATH": str(clients),
            "KNOWLEDGE_CLIENT_ID": client_id,
        }
        operator = dict(runtime)
        retrieve_only = {
            "PATH": os.environ.get("PATH", ""),
            "KNOWLEDGE_SKIP_DOTENV": "true",
            "KNOWLEDGE_RETRIEVE_DSN": runtime["KNOWLEDGE_RETRIEVE_DSN"],
            "KNOWLEDGE_CLIENTS_PATH": str(clients),
            "KNOWLEDGE_CLIENT_ID": client_id,
        }
        for command in (
            [str(cli), "migrate"],
            [str(cli), "collection", "create", "demo"],
            [str(cli), "ingest", str(library), "--collection", "demo", "--dry-run"],
            [str(cli), "ingest", str(library), "--collection", "demo"],
        ):
            _run(command, env=operator, cwd=work)
        search = json.loads(_run([str(cli), "search", "BAY-LOCK-17", "--collection", "demo"], env=operator, cwd=work).stdout)
        if not search["results"]:
            raise RuntimeError("Operator search did not find the demonstration marker")
        source_id = search["results"][0]["source_id"]

        async def search_read(client_cm, expect_hits: bool, passage_id: str | None = None) -> str | None:
            async with client_cm as client:
                found = await client.call_tool("knowledge_search", {"query": "BAY-LOCK-17"})
                payload = found.structured_content or {}
                results = payload.get("results") or []
                if expect_hits:
                    if found.is_error or not results:
                        raise RuntimeError("Approved MCP search did not find BAY-LOCK-17")
                    passage_id = results[0]["passage_id"]
                    read = await client.call_tool("knowledge_read", {"passage_id": passage_id})
                    body = read.structured_content or {}
                    if read.is_error or "BAY-LOCK-17" not in (body.get("content") or ""):
                        raise RuntimeError("MCP read did not return the demonstration marker")
                    citation = body.get("citation") or {}
                    if not citation.get("source_id") or not citation.get("text"):
                        raise RuntimeError("MCP read citation was incomplete")
                    return passage_id
                if results:
                    raise RuntimeError("External MCP client retrieved private content")
                if passage_id:
                    denied_read = await client.call_tool("knowledge_read", {"passage_id": passage_id})
                    detail = " ".join(
                        str(part)
                        for part in (
                            getattr(denied_read, "structured_content", None),
                            getattr(denied_read, "content", None),
                            denied_read,
                        )
                    )
                    if not denied_read.is_error:
                        raise RuntimeError("Unauthorized passage read was not denied")
                    if "Resource not found" not in detail:
                        raise RuntimeError("Authorization denial was not an explicit not-found response")
                    if "Knowledge request failed" in detail:
                        raise RuntimeError("Authorization denial used a generic tool failure")
                return passage_id

        import anyio
        from mcp import Client
        from mcp.client.oauth._bearer import BearerAuth
        from mcp.client.stdio import StdioServerParameters

        stdio = Client(StdioServerParameters(command=str(cli), args=["serve", "--transport", "stdio"], env=retrieve_only))
        anyio.run(search_read, stdio, False)
        _run([str(cli), "source", "disclose", source_id, "--permit", "--confirm"], env=operator, cwd=work)
        stdio = Client(StdioServerParameters(command=str(cli), args=["serve", "--transport", "stdio"], env=retrieve_only))
        passage_id = anyio.run(search_read, stdio, True)
        env["KNOWLEDGE_CLIENTS_PATH"] = str(clients)
        env["KNOWLEDGE_CLIENT_ID"] = client_id
        _run(
            compose + ["-f", str(ROOT / "compose.http.yml"), "-f", str(http_overlay), "up", "-d", "knowledge-hub"],
            env=env,
        )
        deadline = time.time() + 40
        http_ready = False
        while time.time() < deadline:
            probe = subprocess.run(
                ["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", f"http://127.0.0.1:{http_port}/mcp"],
                check=False,
                capture_output=True,
                text=True,
            )
            if probe.stdout.strip() in {"401", "405", "400"}:
                http_ready = True
                break
            time.sleep(1)
        if not http_ready:
            raise RuntimeError("Authenticated HTTP MCP did not become ready")
        http = Client(f"http://127.0.0.1:{http_port}/mcp", auth=BearerAuth(token))
        anyio.run(search_read, http, True)
        _run([str(cli), "source", "disclose", source_id, "--revoke", "--confirm"], env=operator, cwd=work)
        stdio = Client(StdioServerParameters(command=str(cli), args=["serve", "--transport", "stdio"], env=retrieve_only))
        anyio.run(search_read, stdio, False, passage_id)
        http = Client(f"http://127.0.0.1:{http_port}/mcp", auth=BearerAuth(token))
        anyio.run(search_read, http, False, passage_id)
        _run(compose + ["restart", "postgres"], env=env)
        deadline = time.time() + 40
        while time.time() < deadline:
            ping = subprocess.run(
                compose + ["exec", "-T", "postgres", "pg_isready", "-U", "postgres", "-d", "knowledge_hub"],
                check=False,
                capture_output=True,
                text=True,
                env=env,
            )
            if ping.returncode == 0:
                break
            time.sleep(1)
        persist = json.loads(_run([str(cli), "search", "BAY-LOCK-17", "--collection", "demo"], env=operator, cwd=work).stdout)
        if not persist["results"]:
            raise RuntimeError("Search failed after service restart")
        print("Compose end-to-end smoke test passed.")
        print("Automated MCP protocol verification is not a live Cursor IDE connection.")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"Compose end-to-end smoke test failed: {exc}")
        return 1
    finally:
        subprocess.run(
            compose + ["-f", str(ROOT / "compose.http.yml"), "-f", str(http_overlay), "down", "-v", "--remove-orphans"],
            check=False,
            env=env,
            capture_output=True,
        )
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
