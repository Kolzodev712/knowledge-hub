import os
from pathlib import Path

import pytest

from knowledge_hub.config import ConfigError, REPO_ROOT, load_settings


def test_packaged_runtime_assets_exist() -> None:
    from knowledge_hub.migrate import migration_files
    from knowledge_hub.resources import config_file

    names = [name for _version, name, _sql in migration_files()]
    assert "007_version_lifecycle.sql" in names
    assert config_file("domains.json").is_file()
    assert config_file("clients.example.json").is_file()
    assert REPO_ROOT.exists()


def test_invalid_numeric_limit_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KNOWLEDGE_SEARCH_LIMIT_MAX", "nope")
    with pytest.raises(ConfigError):
        load_settings()


def test_retrieval_only_does_not_load_administrative_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / "admin.env"
    env_file.write_text(
        "\n".join(
            [
                "KNOWLEDGE_MIGRATOR_PASSWORD=admin-secret-value",
                "KNOWLEDGE_INGEST_PASSWORD=ingest-secret-value",
                "KNOWLEDGE_RETRIEVE_PASSWORD=retrieve-secret-value",
                "KNOWLEDGE_LIBRARY_PATH=/tmp/should-not-load-library",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("KNOWLEDGE_ENV_FILE", str(env_file))
    monkeypatch.delenv("KNOWLEDGE_SKIP_DOTENV", raising=False)
    monkeypatch.delenv("KNOWLEDGE_MIGRATOR_PASSWORD", raising=False)
    monkeypatch.delenv("KNOWLEDGE_INGEST_PASSWORD", raising=False)
    monkeypatch.delenv("KNOWLEDGE_RETRIEVE_PASSWORD", raising=False)
    monkeypatch.delenv("KNOWLEDGE_LIBRARY_PATH", raising=False)
    load_settings(retrieval_only=True)
    assert os.environ.get("KNOWLEDGE_MIGRATOR_PASSWORD") is None
    assert os.environ.get("KNOWLEDGE_INGEST_PASSWORD") is None
    assert os.environ.get("KNOWLEDGE_LIBRARY_PATH") is None
    assert os.environ.get("KNOWLEDGE_RETRIEVE_PASSWORD") == "retrieve-secret-value"


def test_cwd_env_is_not_loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("KNOWLEDGE_UNRELATED_CWD_MARKER=loaded\n", encoding="utf-8")
    monkeypatch.delenv("KNOWLEDGE_ENV_FILE", raising=False)
    monkeypatch.delenv("KNOWLEDGE_UNRELATED_CWD_MARKER", raising=False)
    load_settings()
    assert os.environ.get("KNOWLEDGE_UNRELATED_CWD_MARKER") is None
