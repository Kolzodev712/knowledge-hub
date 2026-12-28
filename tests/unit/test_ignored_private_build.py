from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _copy_build_tree(tmp_path: Path) -> Path:
    work = tmp_path / "build-src"
    work.mkdir()
    for name in ("pyproject.toml", "README.md", "LICENSE", "MANIFEST.in"):
        shutil.copy2(ROOT / name, work / name)
    shutil.copytree(ROOT / "src", work / "src", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return work


def _build(work: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "build", *extra, "--outdir", str(work / "dist")],
        cwd=work,
        check=False,
        capture_output=True,
        text=True,
        env=os.environ.copy(),
    )


def _assert_clean_artifacts(dist: Path) -> None:
    wheel = next(dist.glob("*.whl"))
    sdist = next(dist.glob("*.tar.gz"))
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        assert not any("demo.private.json" in name for name in names)
        assert not any("synthetic-note.txt" in name for name in names)
        assert not any("unexpected-nested.txt" in name for name in names)
        assert not any("synthetic.sql" in name for name in names)
        assert "knowledge_hub/resources/migrations/007_version_lifecycle.sql" in names
        assert "knowledge_hub/resources/config/clients.example.json" in names
    with tarfile.open(sdist) as archive:
        names = archive.getnames()
        assert not any("demo.private.json" in name for name in names)
        assert not any("synthetic-note.txt" in name for name in names)
        assert not any("unexpected-nested.txt" in name for name in names)
        assert not any("synthetic.sql" in name for name in names)


def test_clean_distribution_build(tmp_path: Path) -> None:
    work = _copy_build_tree(tmp_path)
    built = _build(work)
    assert built.returncode == 0, built.stdout + built.stderr
    _assert_clean_artifacts(work / "dist")


def test_ignored_private_json_cannot_enter_distributions(tmp_path: Path) -> None:
    work = _copy_build_tree(tmp_path)
    private = work / "src" / "knowledge_hub" / "resources" / "config" / "demo.private.json"
    private.write_text('{"marker": "SHOULD-NOT-SHIP"}\n', encoding="utf-8")
    built = _build(work)
    assert built.returncode == 0, built.stdout + built.stderr
    _assert_clean_artifacts(work / "dist")


def test_ignored_research_note_cannot_enter_distributions(tmp_path: Path) -> None:
    work = _copy_build_tree(tmp_path)
    note = work / "src" / "knowledge_hub" / "research" / "synthetic-note.txt"
    note.parent.mkdir()
    note.write_text("synthetic private note\n", encoding="utf-8")
    built = _build(work)
    assert built.returncode == 0, built.stdout + built.stderr
    _assert_clean_artifacts(work / "dist")


def test_unexpected_nested_package_data_cannot_enter_distributions(tmp_path: Path) -> None:
    work = _copy_build_tree(tmp_path)
    nested = work / "src" / "knowledge_hub" / "resources" / "extra" / "unexpected-nested.txt"
    nested.parent.mkdir()
    nested.write_text("nested\n", encoding="utf-8")
    built = _build(work)
    assert built.returncode == 0, built.stdout + built.stderr
    _assert_clean_artifacts(work / "dist")


def test_unexpected_nested_sql_cannot_enter_distributions(tmp_path: Path) -> None:
    work = _copy_build_tree(tmp_path)
    nested = work / "src" / "knowledge_hub" / "resources" / "migrations" / "research" / "synthetic.sql"
    nested.parent.mkdir()
    nested.write_text("-- synthetic private sql\n", encoding="utf-8")
    built = _build(work)
    assert built.returncode == 0, built.stdout + built.stderr
    _assert_clean_artifacts(work / "dist")


def test_direct_wheel_and_sdist_rebuild_stay_clean(tmp_path: Path) -> None:
    work = _copy_build_tree(tmp_path)
    note = work / "src" / "knowledge_hub" / "research" / "synthetic-note.txt"
    note.parent.mkdir()
    note.write_text("synthetic private note\n", encoding="utf-8")
    wheel_build = _build(work, "--wheel")
    assert wheel_build.returncode == 0, wheel_build.stdout + wheel_build.stderr
    wheel = next((work / "dist").glob("*.whl"))
    with zipfile.ZipFile(wheel) as archive:
        assert not any("synthetic-note.txt" in name for name in archive.namelist())
    sdist_dir = tmp_path / "sdist-only"
    sdist_dir.mkdir()
    sdist_build = subprocess.run(
        [sys.executable, "-m", "build", "--sdist", "--outdir", str(sdist_dir)],
        cwd=work,
        check=False,
        capture_output=True,
        text=True,
        env=os.environ.copy(),
    )
    assert sdist_build.returncode == 0, sdist_build.stdout + sdist_build.stderr
    sdist = next(sdist_dir.glob("*.tar.gz"))
    rebuilt = tmp_path / "rebuilt"
    rebuilt.mkdir()
    wheel_from_sdist = subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(rebuilt), str(sdist)],
        cwd=work,
        check=False,
        capture_output=True,
        text=True,
        env=os.environ.copy(),
    )
    assert wheel_from_sdist.returncode == 0, wheel_from_sdist.stdout + wheel_from_sdist.stderr
    rebuilt_wheel = next(rebuilt.glob("*.whl"))
    with zipfile.ZipFile(rebuilt_wheel) as archive:
        assert not any("synthetic-note.txt" in name for name in archive.namelist())
