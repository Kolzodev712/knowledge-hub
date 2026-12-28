from __future__ import annotations

import importlib.util
import io
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_wheel(path: Path, names: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, payload in names.items():
            archive.writestr(name, payload)


def _minimal_wheel_files() -> dict[str, bytes]:
    dist = _load("validate_dist")
    files = {name: b"ok" for name in dist.WHEEL_PACKAGE_FILES}
    for item in dist.RUNTIME_CONFIG:
        files[f"knowledge_hub/resources/config/{item}"] = b"{}"
    for item in dist.RUNTIME_MIGRATIONS:
        files[f"knowledge_hub/resources/migrations/{item}"] = b"-- sql"
    files["knowledge_hub-0.3.1.dist-info/METADATA"] = b"Name: knowledge-hub"
    return files


def test_clean_wheel_allowlist_passes(tmp_path: Path) -> None:
    dist = _load("validate_dist")
    wheel = tmp_path / "knowledge_hub-0.3.1-py3-none-any.whl"
    _write_wheel(wheel, _minimal_wheel_files())
    assert dist.inspect_wheel(wheel) == []


def test_contaminated_wheel_is_rejected(tmp_path: Path) -> None:
    dist = _load("validate_dist")
    files = _minimal_wheel_files()
    files["knowledge_hub/resources/config/demo.private.json"] = b'{"secret": true}'
    wheel = tmp_path / "bad.whl"
    _write_wheel(wheel, files)
    problems = dist.inspect_wheel(wheel)
    assert problems
    assert any("demo.private.json" in item for item in problems)


def _minimal_sdist_members(dist) -> list[tuple[str, bytes]]:
    members = [
        ("knowledge_hub-0.3.1/LICENSE", b"MIT"),
        ("knowledge_hub-0.3.1/MANIFEST.in", b"include LICENSE"),
        ("knowledge_hub-0.3.1/README.md", b"readme"),
        ("knowledge_hub-0.3.1/pyproject.toml", b"[project]"),
        ("knowledge_hub-0.3.1/PKG-INFO", b"Name: knowledge-hub"),
        ("knowledge_hub-0.3.1/setup.cfg", b"[egg_info]"),
    ]
    for name in dist.WHEEL_PACKAGE_FILES:
        members.append((f"knowledge_hub-0.3.1/src/{name}", b"ok"))
    for item in dist.RUNTIME_CONFIG:
        members.append((f"knowledge_hub-0.3.1/src/knowledge_hub/resources/config/{item}", b"{}"))
    for item in dist.RUNTIME_MIGRATIONS:
        members.append((f"knowledge_hub-0.3.1/src/knowledge_hub/resources/migrations/{item}", b"-- sql"))
    return members


def _write_sdist(path: Path, members: list[tuple[str, bytes]]) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, payload in members:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))


def test_clean_sdist_allowlist_passes(tmp_path: Path) -> None:
    dist = _load("validate_dist")
    sdist = tmp_path / "knowledge_hub-0.3.1.tar.gz"
    _write_sdist(sdist, _minimal_sdist_members(dist))
    assert dist.inspect_sdist(sdist) == []


def test_contaminated_sdist_is_rejected(tmp_path: Path) -> None:
    dist = _load("validate_dist")
    sdist = tmp_path / "knowledge_hub-0.3.1.tar.gz"
    members = _minimal_sdist_members(dist)
    members.append(
        ("knowledge_hub-0.3.1/src/knowledge_hub/resources/config/demo.private.json", b'{"private": true}')
    )
    _write_sdist(sdist, members)
    problems = dist.inspect_sdist(sdist)
    assert problems
    assert any("demo.private.json" in item for item in problems)


def test_contaminated_wheel_rejects_research_note(tmp_path: Path) -> None:
    dist = _load("validate_dist")
    files = _minimal_wheel_files()
    files["knowledge_hub/research/synthetic-note.txt"] = b"synthetic private note"
    wheel = tmp_path / "bad-research.whl"
    _write_wheel(wheel, files)
    problems = dist.inspect_wheel(wheel)
    assert problems
    assert any("synthetic-note.txt" in item for item in problems)


def test_sdist_rejects_database_dump(tmp_path: Path) -> None:
    dist = _load("validate_dist")
    sdist = tmp_path / "knowledge_hub-0.3.1.tar.gz"
    members = _minimal_sdist_members(dist)
    members.append(("knowledge_hub-0.3.1/dumps/knowledge_hub.dump", b"PGDMP"))
    _write_sdist(sdist, members)
    problems = dist.inspect_sdist(sdist)
    assert problems
    assert any("dump" in item for item in problems)


def test_manifest_does_not_graft_the_package_tree() -> None:
    text = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    assert "graft src/knowledge_hub" not in text
    assert "recursive-include src/knowledge_hub/resources/migrations *.sql" not in text
    for name in (
        "001_schema.sql",
        "002_privileges.sql",
        "003_admin_reads.sql",
        "004_collections_policy.sql",
        "005_privileges.sql",
        "006_release_hardening.sql",
        "007_version_lifecycle.sql",
    ):
        assert f"include src/knowledge_hub/resources/migrations/{name}" in text


def test_contaminated_sdist_rejects_nested_sql(tmp_path: Path) -> None:
    dist = _load("validate_dist")
    sdist = tmp_path / "knowledge_hub-0.3.1.tar.gz"
    members = _minimal_sdist_members(dist)
    members.append(
        (
            "knowledge_hub-0.3.1/src/knowledge_hub/resources/migrations/research/synthetic.sql",
            b"-- synthetic private sql",
        )
    )
    _write_sdist(sdist, members)
    problems = dist.inspect_sdist(sdist)
    assert problems
    assert any("synthetic.sql" in item or "research" in item for item in problems)


def test_missing_secret_scanner_is_not_success(monkeypatch) -> None:
    scan = _load("secret_scan")
    monkeypatch.setattr(scan.shutil, "which", lambda _name: None)
    problems = scan.scan(ROOT)
    assert problems
    assert "not installed" in problems[0]
