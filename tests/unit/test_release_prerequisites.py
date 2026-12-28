from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("verify_release", ROOT / "scripts" / "verify_release.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_missing_docker_does_not_invoke_compose(monkeypatch) -> None:
    verify = _load()
    calls: list[list[str]] = []

    def fake_which(name: str):
        if name == "docker":
            return None
        if name == "gitleaks":
            return "/usr/bin/gitleaks"
        return "/usr/bin/" + name

    def fake_run(command, *, cwd, env=None):
        calls.append(command)
        class Result:
            returncode = 0
            stdout = "8.30.1"
            stderr = ""
        if command[:2] == ["docker", "compose"]:
            raise AssertionError("Docker Compose must not run when Docker is unavailable")
        return Result()

    monkeypatch.setattr(verify.shutil, "which", fake_which)
    monkeypatch.setattr(verify, "_run", fake_run)
    monkeypatch.setattr(verify, "_tool", lambda name: f"/tmp/{name}")
    missing = verify.check_prerequisites()
    assert any("Docker Engine is required" in item for item in missing)
    assert not any(command[:2] == ["docker", "compose"] for command in calls)


def test_prerequisite_failures_are_listed_without_traceback(monkeypatch, capsys) -> None:
    verify = _load()
    monkeypatch.setattr(verify, "check_prerequisites", lambda: ["Docker Engine is required", "pip-audit is required"])
    monkeypatch.setattr(verify.sys, "argv", ["verify_release.py"])
    code = verify.main()
    captured = capsys.readouterr()
    assert code == 1
    assert "FAILED" in captured.out
    assert "Docker Engine is required" in captured.out
    assert "pip-audit is required" in captured.out
    assert "Traceback" not in captured.out
    assert "Traceback" not in captured.err


def test_gitleaks_version_must_match_exactly() -> None:
    scan = importlib.util.spec_from_file_location("secret_scan", ROOT / "scripts" / "secret_scan.py")
    assert scan and scan.loader
    module = importlib.util.module_from_spec(scan)
    scan.loader.exec_module(module)
    assert module.reported_version("8.30.1") == "8.30.1"
    assert module.reported_version("gitleaks version 8.30.1") == "8.30.1"
    assert module.reported_version("8.30.10") != "8.30.1"
