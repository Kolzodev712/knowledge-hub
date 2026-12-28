from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_export(tmp_path: Path) -> Path:
    export = tmp_path / "export"
    export.mkdir()
    (export / ".dockerignore").write_text(".env\n*.private.json\n*.pem\n*.key\ncredentials.json\n", encoding="utf-8")
    (export / ".env.example").write_text("POSTGRES_PASSWORD=change-me\n", encoding="utf-8")
    (export / ".env.mcp.example").write_text("KNOWLEDGE_RETRIEVE_PASSWORD=change-me\n", encoding="utf-8")
    (export / "README.md").write_text("synthetic export\n", encoding="utf-8")
    return export


FIXTURES = {
    ".env": "POSTGRES_PASSWORD=secret\n",
    ".env.mcp": "KNOWLEDGE_RETRIEVE_PASSWORD=secret\n",
    ".env.local": "TOKEN=secret\n",
    "server.pem": "synthetic-certificate\n",
    "server.key": "synthetic-key\n",
    "config.private.json": "{}\n",
    "config.local.json": "{}\n",
    "credentials.json": "{}\n",
    "clients.json": "{}\n",
    "backup.sql.gz": "gz",
    "notes.sqlite": "sqlite",
    "notes.db": "db",
    "knowledge_hub.dump": "PGDMP",
}


@pytest.mark.parametrize("name,payload", list(FIXTURES.items()))
def test_export_rejects_private_fixture(tmp_path: Path, name: str, payload: str) -> None:
    rules = _load("privacy_rules")
    export = _write_export(tmp_path)
    target = export / name
    if name.endswith(".gz"):
        target.write_bytes(b"\x1f\x8b synthetic")
    else:
        target.write_text(payload, encoding="utf-8")
    problems = rules.inspect_tree(export, mode="filesystem")
    assert problems
    assert all("secret" not in item.lower() or "credential" in item.lower() or "forbidden" in item.lower() for item in problems)


def test_export_permits_reviewed_env_templates(tmp_path: Path) -> None:
    rules = _load("privacy_rules")
    export = _write_export(tmp_path)
    assert rules.inspect_tree(export, mode="filesystem") == []


def test_export_rejects_nested_private_directories(tmp_path: Path) -> None:
    rules = _load("privacy_rules")
    export = _write_export(tmp_path)
    nested = export / "var" / "private-library" / "notes.txt"
    nested.parent.mkdir(parents=True)
    nested.write_text("synthetic private note\n", encoding="utf-8")
    research = export / "src" / "knowledge_hub" / "research" / "synthetic-note.txt"
    research.parent.mkdir(parents=True)
    research.write_text("synthetic research\n", encoding="utf-8")
    catalog = export / "config" / "sources.private.json"
    catalog.parent.mkdir()
    catalog.write_text("{}\n", encoding="utf-8")
    extracted = export / "library" / "extracted" / "passage.md"
    extracted.parent.mkdir(parents=True)
    extracted.write_text("synthetic passage\n", encoding="utf-8")
    problems = rules.inspect_tree(export, mode="filesystem")
    joined = " ".join(problems)
    assert "private-library" in joined
    assert "research" in joined
    assert "sources.private.json" in joined
    assert "extracted" in joined


def test_export_rejects_unexpected_symlink(tmp_path: Path) -> None:
    rules = _load("privacy_rules")
    export = _write_export(tmp_path)
    target = export / "README.md"
    link = export / "linked-readme.md"
    os.symlink(target, link)
    problems = rules.inspect_tree(export, mode="filesystem")
    assert any("symbolic link" in item for item in problems)


def test_export_examines_ignored_files_that_exist(tmp_path: Path) -> None:
    rules = _load("privacy_rules")
    export = _write_export(tmp_path)
    ignored = export / ".env"
    ignored.write_text("POSTGRES_PASSWORD=secret\n", encoding="utf-8")
    problems = rules.inspect_tree(export, mode="filesystem")
    assert any(".env" in item for item in problems)
