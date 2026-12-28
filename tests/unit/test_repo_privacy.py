import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _privacy_command(*extra: str) -> list[str]:
    command = [sys.executable, str(ROOT / "scripts" / "validate_repo.py"), "--root", str(ROOT)]
    if not (ROOT / ".git").exists():
        command.append("--export")
    command.extend(extra)
    return command


def test_privacy_validator_passes() -> None:
    result = subprocess.run(
        _privacy_command(),
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _copy_validators(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("validate_repo.py", "secret_scan.py", "validate_dist.py", "privacy_rules.py"):
        shutil.copy2(ROOT / "scripts" / name, destination / name)


def test_privacy_validator_rejects_synthetic_binary_document(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    (repo / "notes.pdf").write_bytes(b"%PDF-1.4 synthetic")
    (repo / ".dockerignore").write_text(".env\n*.private.json\n*.pem\n*.key\ncredentials.json\n", encoding="utf-8")
    subprocess.run(["git", "add", "notes.pdf", ".dockerignore"], cwd=repo, check=True, capture_output=True)
    _copy_validators(repo)
    result = subprocess.run(
        [sys.executable, str(repo / "validate_repo.py"), "--root", str(repo)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "forbidden artifact" in result.stdout
    assert "synthetic" not in result.stdout


def test_privacy_validator_fails_when_git_inspection_fails(tmp_path: Path) -> None:
    _copy_validators(tmp_path)
    result = subprocess.run(
        [sys.executable, str(tmp_path / "validate_repo.py"), "--root", str(tmp_path)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "Git inspection could not be performed" in result.stdout


def test_export_privacy_validator_passes_without_git_metadata(tmp_path: Path) -> None:
    export = tmp_path / "export"
    shutil.copytree(
        ROOT,
        export,
        ignore=shutil.ignore_patterns(".git", ".venv", "dist", "__pycache__", ".pytest_cache", "*.pyc"),
    )
    assert not (export / ".git").exists()
    result = subprocess.run(
        [sys.executable, str(export / "scripts" / "validate_repo.py"), "--root", str(export), "--export"],
        cwd=export,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_clean_source_export_without_git_runs_privacy_tests(tmp_path: Path) -> None:
    export = tmp_path / "export"
    shutil.copytree(
        ROOT,
        export,
        ignore=shutil.ignore_patterns(".git", ".venv", "dist", "__pycache__", ".pytest_cache", "*.pyc"),
    )
    env = os.environ.copy()
    env["KNOWLEDGE_SKIP_DOTENV"] = "true"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--override-ini", "addopts=", "-q", "tests/unit/test_repo_privacy.py::test_privacy_validator_passes"],
        cwd=export,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
