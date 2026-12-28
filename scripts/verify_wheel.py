#!/usr/bin/env python3
"""Install a built wheel in a fresh environment and exercise runtime resources."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return str(sock.getsockname()[1])


def _inspect_wheel(wheel: Path) -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    from validate_dist import inspect_sdist, inspect_wheel

    problems = inspect_wheel(wheel)
    sdists = sorted((ROOT / "dist").glob("*.tar.gz"))
    if not sdists:
        raise SystemExit("Source distribution is required in dist/")
    problems.extend(inspect_sdist(sdists[-1]))
    if problems:
        raise SystemExit("Distribution contains unauthorized artifacts: " + "; ".join(problems))


def main() -> int:
    wheels = sorted((ROOT / "dist").glob("*.whl"))
    sdists = sorted((ROOT / "dist").glob("*.tar.gz"))
    if not wheels or not sdists:
        print("Wheel and source distribution are required in dist/")
        return 1
    wheel = wheels[-1]
    _inspect_wheel(wheel)
    with tempfile.TemporaryDirectory(prefix="kh-wheel-") as raw:
        work = Path(raw)
        env_dir = work / "venv"
        venv.EnvBuilder(with_pip=True).create(env_dir)
        python = env_dir / "bin" / "python"
        cli = env_dir / "bin" / "knowledge-hub"
        subprocess.run([str(python), "-m", "pip", "install", str(wheel)], check=True)
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        env["KNOWLEDGE_SKIP_DOTENV"] = "true"
        help_run = subprocess.run([str(cli), "--help"], check=False, capture_output=True, text=True, env=env, cwd=work)
        if help_run.returncode != 0:
            print(help_run.stderr)
            return 1
        probe = subprocess.run(
            [
                str(python),
                "-c",
                "from knowledge_hub.migrate import migration_files; from knowledge_hub.resources import config_file; "
                "assert migration_files(); assert config_file('clients.example.json').is_file(); print('resources-ok')",
            ],
            check=False,
            capture_output=True,
            text=True,
            env=env,
            cwd=work,
        )
        if probe.returncode != 0 or "resources-ok" not in probe.stdout:
            print(probe.stdout)
            print(probe.stderr)
            return 1

        port = _free_port()
        container = f"kh-wheel-pg-{port}"
        subprocess.run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                container,
                "-e",
                "POSTGRES_PASSWORD=test-super",
                "-p",
                f"127.0.0.1:{port}:5432",
                "postgres:19.0",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        try:
            deadline = time.time() + 40
            ready = False
            while time.time() < deadline:
                ping = subprocess.run(
                    [str(python), "-c", "import psycopg; psycopg.connect('postgresql://postgres:test-super@127.0.0.1:%s/postgres', connect_timeout=2).close()" % port],
                    check=False,
                    capture_output=True,
                    env=env,
                )
                if ping.returncode == 0:
                    ready = True
                    break
                time.sleep(0.5)
            if not ready:
                print("Disposable PostgreSQL did not become ready")
                return 1
            setup = f"""
import psycopg
conn = psycopg.connect('postgresql://postgres:test-super@127.0.0.1:{port}/postgres', autocommit=True)
conn.execute('CREATE DATABASE kh_wheel')
conn.execute("CREATE ROLE kh_migrator LOGIN PASSWORD 'test-migrator'")
conn.execute("CREATE ROLE kh_ingest LOGIN PASSWORD 'test-ingest'")
conn.execute("CREATE ROLE kh_retrieve LOGIN PASSWORD 'test-retrieve'")
conn.execute('GRANT CONNECT, CREATE ON DATABASE kh_wheel TO kh_migrator')
conn.execute('GRANT CONNECT ON DATABASE kh_wheel TO kh_ingest, kh_retrieve')
conn.close()
conn = psycopg.connect('postgresql://postgres:test-super@127.0.0.1:{port}/kh_wheel', autocommit=True)
conn.execute('GRANT USAGE, CREATE ON SCHEMA public TO kh_migrator')
conn.execute('GRANT USAGE ON SCHEMA public TO kh_ingest, kh_retrieve')
conn.execute('ALTER ROLE kh_retrieve SET default_transaction_read_only = on')
conn.close()
"""
            subprocess.run([str(python), "-c", setup], check=True, env=env)
            library = work / "library"
            library.mkdir()
            clients = work / "clients.json"
            clients.write_text(
                json.dumps(
                    {
                        "clients": [
                            {
                                "client_id": "wheel-reader",
                                "allowed_collections": ["demo"],
                                "local_inference": True,
                                "external_model_disclosure": False,
                                "allow_export": False,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            runtime = env.copy()
            runtime.update(
                {
                    "KNOWLEDGE_LIBRARY_PATH": str(library),
                    "KNOWLEDGE_REQUIRE_LIBRARY": "true",
                    "KNOWLEDGE_MIGRATOR_DSN": f"postgresql://kh_migrator:test-migrator@127.0.0.1:{port}/kh_wheel",
                    "KNOWLEDGE_INGEST_DSN": f"postgresql://kh_ingest:test-ingest@127.0.0.1:{port}/kh_wheel",
                    "KNOWLEDGE_RETRIEVE_DSN": f"postgresql://kh_retrieve:test-retrieve@127.0.0.1:{port}/kh_wheel",
                    "KNOWLEDGE_CLIENTS_PATH": str(clients),
                    "KNOWLEDGE_CLIENT_ID": "wheel-reader",
                    "KNOWLEDGE_SKIP_DOTENV": "true",
                }
            )
            for command in (
                [str(cli), "migrate"],
                [str(cli), "collection", "create", "demo"],
            ):
                completed = subprocess.run(command, check=False, capture_output=True, text=True, env=runtime, cwd=work)
                if completed.returncode != 0:
                    print(completed.stdout)
                    print(completed.stderr)
                    return 1
            doc = library / "wheel-demo.md"
            doc.write_text("# Wheel demo\n\nInstalled wheel phrase WHEEL-OK-1.\n", encoding="utf-8")
            ingest = subprocess.run(
                [str(cli), "ingest", str(doc), "--collection", "demo"],
                check=False,
                capture_output=True,
                text=True,
                env=runtime,
                cwd=work,
            )
            if ingest.returncode != 0:
                print(ingest.stdout)
                print(ingest.stderr)
                return 1
            search = subprocess.run(
                [str(cli), "search", "WHEEL-OK-1"],
                check=False,
                capture_output=True,
                text=True,
                env=runtime,
                cwd=work,
            )
            if search.returncode != 0 or "WHEEL-OK-1" not in search.stdout:
                print(search.stdout)
                print(search.stderr)
                return 1
            payload = json.loads(search.stdout)
            passage_id = payload["results"][0]["passage_id"]
            read = subprocess.run(
                [str(cli), "read", passage_id],
                check=False,
                capture_output=True,
                text=True,
                env=runtime,
                cwd=work,
            )
            if read.returncode != 0 or "WHEEL-OK-1" not in read.stdout:
                print(read.stdout)
                print(read.stderr)
                return 1
            serve = subprocess.Popen(
                [str(cli), "serve", "--transport", "stdio"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=runtime,
                cwd=work,
            )
            try:
                assert serve.stdin is not None
                init = {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "wheel-verify", "version": "0"},
                    },
                }
                serve.stdin.write((json.dumps(init) + "\n").encode("utf-8"))
                serve.stdin.flush()
                line = serve.stdout.readline() if serve.stdout is not None else b""
                if b"knowledge-hub" not in line and b"result" not in line:
                    print(line)
                    print(serve.stderr.read() if serve.stderr is not None else b"")
                    return 1
            finally:
                serve.kill()
                serve.wait(timeout=5)
        finally:
            subprocess.run(["docker", "rm", "-f", container], check=False, capture_output=True)
    print(f"Wheel verification passed for {wheel.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
