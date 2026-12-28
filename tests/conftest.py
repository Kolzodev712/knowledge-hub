from __future__ import annotations

import json
import os
import socket
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import psycopg
import pytest

from knowledge_hub.collections import create_collection
from knowledge_hub.config import Settings, load_settings
from knowledge_hub.migrate import migrate

ROOT = Path(__file__).resolve().parents[1]
SESSION = uuid.uuid4().hex[:10]
CONTAINER = f"knowledge-hub-test-pg-{SESSION}"
TEST_DB = f"kh_test_{SESSION}"
_CONTAINER_STARTED = False


def _isolate_process_env() -> None:
    blocked_prefixes = ("KNOWLEDGE_", "POSTGRES_")
    for key in list(os.environ):
        if key.startswith(blocked_prefixes) and key not in {
            "KNOWLEDGE_TEST_KEEP",
        }:
            # Tests must not inherit a developer's production configuration.
            if key.startswith("KNOWLEDGE_TEST_"):
                continue
            os.environ.pop(key, None)
    handle = tempfile.NamedTemporaryFile("w", prefix="kh-test-env-", suffix=".env", delete=False)
    handle.write("# isolated test environment\n")
    handle.close()
    os.environ["KNOWLEDGE_ENV_FILE"] = handle.name
    os.environ["KNOWLEDGE_SKIP_DOTENV"] = "true"


_isolate_process_env()


def _free_port() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return str(sock.getsockname()[1])


TEST_PORT = _free_port()


def _admin_dsn(database: str = "postgres") -> str:
    return f"postgresql://postgres:test-super@127.0.0.1:{TEST_PORT}/{database}"


def reject_external_admin_dsn(dsn: str | None) -> None:
    if dsn:
        raise RuntimeError(
            "External administrative database connections are not supported. "
            "Tests start a disposable PostgreSQL container."
        )


def _ensure_postgres() -> None:
    global _CONTAINER_STARTED
    reject_external_admin_dsn(os.environ.get("KNOWLEDGE_TEST_ADMIN_DSN"))
    subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--name",
            CONTAINER,
            "-e",
            "POSTGRES_PASSWORD=test-super",
            "-e",
            "POSTGRES_DB=postgres",
            "-p",
            f"127.0.0.1:{TEST_PORT}:5432",
            "postgres:19.0",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    _CONTAINER_STARTED = True
    deadline = time.time() + 40
    while time.time() < deadline:
        try:
            with psycopg.connect(_admin_dsn(), connect_timeout=2) as conn:
                conn.execute("SELECT 1")
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("Test PostgreSQL did not become ready")


def _ensure_database_and_roles() -> None:
    with psycopg.connect(_admin_dsn(), autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{TEST_DB}"')
        conn.execute(
            """
            DO $$
            BEGIN
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kh_migrator') THEN
                CREATE ROLE kh_migrator LOGIN PASSWORD 'test-migrator';
              END IF;
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kh_ingest') THEN
                CREATE ROLE kh_ingest LOGIN PASSWORD 'test-ingest';
              END IF;
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kh_retrieve') THEN
                CREATE ROLE kh_retrieve LOGIN PASSWORD 'test-retrieve';
              END IF;
            END
            $$;
            """
        )
        conn.execute(f'GRANT CONNECT, CREATE ON DATABASE "{TEST_DB}" TO kh_migrator')
        conn.execute(f'GRANT CONNECT ON DATABASE "{TEST_DB}" TO kh_ingest, kh_retrieve')
    with psycopg.connect(_admin_dsn(TEST_DB), autocommit=True) as conn:
        conn.execute("GRANT USAGE, CREATE ON SCHEMA public TO kh_migrator")
        conn.execute("GRANT USAGE ON SCHEMA public TO kh_ingest, kh_retrieve")
        conn.execute("ALTER ROLE kh_retrieve SET default_transaction_read_only = on")


def _cleanup_postgres() -> None:
    if not _CONTAINER_STARTED:
        return
    subprocess.run(["docker", "rm", "-f", CONTAINER], check=False, capture_output=True)


@pytest.fixture(scope="session")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    try:
        _ensure_postgres()
        _ensure_database_and_roles()
        library = tmp_path_factory.mktemp("library")
        clients = tmp_path_factory.mktemp("clients") / "clients.json"
        clients.write_text(
            json.dumps(
                {
                    "clients": [
                        {
                            "client_id": "test-local",
                            "allowed_collections": ["test"],
                            "external_model_disclosure": False,
                            "local_inference": True,
                            "allow_export": False,
                        },
                        {
                            "client_id": "test-remote-model",
                            "allowed_collections": ["test"],
                            "external_model_disclosure": True,
                            "local_inference": False,
                            "allow_export": False,
                        },
                        {
                            "client_id": "test-no-inference",
                            "allowed_collections": ["test"],
                            "external_model_disclosure": False,
                            "local_inference": False,
                            "allow_export": False,
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )
        os.environ["KNOWLEDGE_LIBRARY_PATH"] = str(library)
        os.environ["KNOWLEDGE_REQUIRE_LIBRARY"] = "true"
        os.environ["KNOWLEDGE_MIGRATOR_DSN"] = (
            f"postgresql://kh_migrator:test-migrator@127.0.0.1:{TEST_PORT}/{TEST_DB}"
        )
        os.environ["KNOWLEDGE_INGEST_DSN"] = (
            f"postgresql://kh_ingest:test-ingest@127.0.0.1:{TEST_PORT}/{TEST_DB}"
        )
        os.environ["KNOWLEDGE_RETRIEVE_DSN"] = (
            f"postgresql://kh_retrieve:test-retrieve@127.0.0.1:{TEST_PORT}/{TEST_DB}"
        )
        os.environ["KNOWLEDGE_FETCH_ENABLED"] = "false"
        os.environ["KNOWLEDGE_DOCUMENTATION_PROVIDER"] = "false"
        os.environ["KNOWLEDGE_CLIENTS_PATH"] = str(clients)
        os.environ["KNOWLEDGE_CLIENT_ID"] = "test-local"
        os.environ.pop("KNOWLEDGE_CATALOG_PATH", None)
        loaded = load_settings()
        migrate(loaded)
        create_collection(loaded, "test", title="Test collection")
        yield loaded
    finally:
        _cleanup_postgres()


@pytest.fixture
def library(settings: Settings) -> Path:
    assert settings.library_path is not None
    return settings.library_path
