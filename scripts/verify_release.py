#!/usr/bin/env python3
"""Single local release verification entry point. Hosted CI is intentionally unused."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINNED_GITLEAKS = "8.30.1"
ALLOWED_GITHUB = {
    "ISSUE_TEMPLATE",
    "PULL_REQUEST_TEMPLATE.md",
    "CODEOWNERS",
    "dependabot.yml",
    "FUNDING.yml",
}


def _status_line(name: str, status: str, detail: str = "") -> None:
    suffix = f" {detail}" if detail else ""
    print(f"{status:11} {name}{suffix}")


def _run(command: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, env=env, check=False, capture_output=True, text=True)


def _tool(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    candidate = Path(sys.executable).parent / name
    if candidate.exists():
        return str(candidate)
    resolved = Path(sys.executable).resolve().parent / name
    if resolved.exists():
        return str(resolved)
    return None


def check_prerequisites() -> list[str]:
    missing: list[str] = []
    python = sys.executable
    if sys.version_info < (3, 11):
        missing.append(f"Python 3.11 or newer is required, found {sys.version.split()[0]}")
    for module in ("pytest", "build", "anyio"):
        probe = _run([python, "-c", f"import {module}"], cwd=ROOT)
        if probe.returncode != 0:
            missing.append(f"Python package {module} is required")
    if _tool("pip-audit") is None:
        missing.append("pip-audit is required")
    if _tool("pip-licenses") is None:
        missing.append("pip-licenses is required")
    docker = shutil.which("docker")
    if docker is None:
        missing.append("Docker Engine is required")
    else:
        try:
            daemon = _run(["docker", "info"], cwd=ROOT)
        except OSError as exc:
            missing.append(f"Docker daemon is unavailable ({exc})")
        else:
            if daemon.returncode != 0:
                missing.append("Docker daemon is unavailable")
        try:
            compose = _run(["docker", "compose", "version"], cwd=ROOT)
        except OSError as exc:
            missing.append(f"Docker Compose is required ({exc})")
        else:
            if compose.returncode != 0:
                missing.append("Docker Compose is required")
    gitleaks = shutil.which("gitleaks")
    if gitleaks is None:
        missing.append("pinned Gitleaks 8.30.1 is required")
    else:
        try:
            version = _run([gitleaks, "version"], cwd=ROOT)
        except OSError as exc:
            missing.append(f"pinned Gitleaks 8.30.1 is required ({exc})")
        else:
            reported = (version.stdout or version.stderr or "").strip()
            found = None
            for token in reported.replace("v", " ").split():
                if token.count(".") == 2 and all(part.isdigit() for part in token.split(".")):
                    found = token
                    break
            if found != PINNED_GITLEAKS:
                missing.append(f"Gitleaks {PINNED_GITLEAKS} is required, found {found or reported or 'unknown'}")
    return missing


def _isolated_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("KNOWLEDGE_", "POSTGRES_")) and not key.startswith("KNOWLEDGE_TEST_"):
            env.pop(key, None)
    env["KNOWLEDGE_SKIP_DOTENV"] = "true"
    handle = tempfile.NamedTemporaryFile("w", prefix="kh-verify-env-", suffix=".env", delete=False)
    handle.write("# isolated verification environment\n")
    handle.close()
    env["KNOWLEDGE_ENV_FILE"] = handle.name
    return env


def _docs_consistent(root: Path) -> list[str]:
    problems: list[str] = []
    readme = (root / "README.md").read_text(encoding="utf-8")
    cursor_clients = json.loads((root / "integrations" / "cursor" / "clients.example.json").read_text(encoding="utf-8"))
    packaged = json.loads(
        (root / "src" / "knowledge_hub" / "resources" / "config" / "clients.example.json").read_text(encoding="utf-8")
    )
    remote = json.loads((root / "integrations" / "cursor" / "mcp.example.json").read_text(encoding="utf-8"))
    local = json.loads((root / "integrations" / "cursor" / "mcp.local.example.json").read_text(encoding="utf-8"))
    if "collection create demo" not in readme:
        problems.append("README demonstration collection is not demo")
    if "BAY-LOCK-17" not in readme:
        problems.append("README demonstration search is not BAY-LOCK-17")
    if "example-remote" not in readme:
        problems.append("README must document example-remote")
    client_ids = {item["client_id"] for item in cursor_clients["clients"]}
    packaged_ids = {item["client_id"] for item in packaged["clients"]}
    if client_ids != {"example-remote", "example-local"}:
        problems.append("Cursor example clients must be example-remote and example-local")
    if packaged_ids != {"example-remote", "example-local"}:
        problems.append("Packaged example clients must be example-remote and example-local")
    for item in cursor_clients["clients"] + packaged["clients"]:
        if item.get("allowed_collections") != ["demo"]:
            problems.append(f"{item.get('client_id')} must use collection demo")
    if remote["mcpServers"]["knowledge-hub"]["env"]["KNOWLEDGE_CLIENT_ID"] != "example-remote":
        problems.append("mcp.example.json must use example-remote")
    if local["mcpServers"]["knowledge-hub"]["env"]["KNOWLEDGE_CLIENT_ID"] != "example-local":
        problems.append("mcp.local.example.json must use example-local")
    blob = json.dumps(cursor_clients) + json.dumps(packaged)
    if "public-manuals" in blob or "example-reader" in blob:
        problems.append("obsolete demonstration identifiers remain")
    github = root / ".github"
    if github.exists():
        if (github / "workflows").exists():
            problems.append("hosted CI configuration must remain absent")
        unexpected = []
        for child in github.iterdir():
            if child.name not in ALLOWED_GITHUB:
                unexpected.append(child.name)
        if unexpected:
            problems.append("unexpected .github configuration: " + ", ".join(sorted(unexpected)))
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Local Knowledge Hub release verification")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--export", action="store_true", help="Verify a public source export without private Git history")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    env = _isolated_env()
    results: dict[str, str] = {}
    export_mode = args.export or not (root / ".git").exists()

    try:
        missing = check_prerequisites()
    except Exception as exc:  # noqa: BLE001
        _status_line("prerequisites", "FAILED", str(exc))
        print("Release verification stopped before expensive operations.")
        return 1
    if missing:
        _status_line("prerequisites", "FAILED", "; ".join(missing))
        print("Release verification stopped before expensive operations.")
        return 1
    _status_line("prerequisites", "PASSED")
    results["prerequisites"] = "PASSED"

    def record(name: str, completed: subprocess.CompletedProcess[str] | None, *, skipped: str | None = None) -> None:
        if skipped:
            _status_line(name, "UNVERIFIED", skipped)
            results[name] = "UNVERIFIED"
            return
        assert completed is not None
        if completed.returncode == 0:
            _status_line(name, "PASSED")
            results[name] = "PASSED"
            return
        _status_line(name, "FAILED")
        detail = (completed.stdout + completed.stderr).strip()
        if detail:
            print(detail[-4000:])
        results[name] = "FAILED"

    record("python-compilation", _run([sys.executable, "-m", "compileall", "-q", "src", "tests", "scripts"], cwd=root, env=env))
    record("pytest", _run([sys.executable, "-m", "pytest", "--override-ini", "addopts=", "-q"], cwd=root, env=env))
    pytest_ok = results["pytest"] == "PASSED"
    record("postgresql-integration", _run([sys.executable, "-m", "pytest", "--override-ini", "addopts=", "-q", "tests/integration"], cwd=root, env=env) if pytest_ok else None, skipped=None if pytest_ok else "pytest failed")
    if not pytest_ok:
        results["postgresql-integration"] = "FAILED"
        _status_line("postgresql-integration", "FAILED", "complete pytest suite failed")
    record(
        "migration-compatibility",
        _run(
            [
                sys.executable,
                "-m",
                "pytest",
                "--override-ini",
                "addopts=",
                "-q",
                "tests/integration/test_review_corrections.py",
                "tests/integration/test_release_corrections.py",
                "tests/integration/test_release_hardening.py",
            ],
            cwd=root,
            env=env,
        )
        if pytest_ok
        else None,
        skipped=None if pytest_ok else "pytest failed",
    )
    if not pytest_ok:
        results["migration-compatibility"] = "FAILED"
        _status_line("migration-compatibility", "FAILED", "complete pytest suite failed")

    if export_mode:
        record(
            "repository-privacy",
            _run([sys.executable, str(root / "scripts" / "validate_repo.py"), "--root", str(root), "--export"], cwd=root, env=env),
        )
        record(
            "filesystem-export-privacy",
            _run([sys.executable, str(root / "scripts" / "validate_repo.py"), "--root", str(root), "--export"], cwd=root, env=env),
        )
        record(
            "secret-scan-directory",
            _run(
                [sys.executable, str(root / "scripts" / "secret_scan.py"), "--root", str(root), "--mode", "directory", "--filesystem"],
                cwd=root,
                env=env,
            ),
        )
        record("secret-scan-history", None, skipped="public source export verification does not require private development history")
    else:
        record("repository-privacy", _run([sys.executable, str(root / "scripts" / "validate_repo.py"), "--root", str(root)], cwd=root, env=env))
        export_dir = Path(tempfile.mkdtemp(prefix="kh-export-check-"))
        try:
            archived = subprocess.run(
                ["git", "archive", "--format=tar", "HEAD"],
                cwd=root,
                check=False,
                capture_output=True,
            )
            if archived.returncode != 0:
                record("filesystem-export-privacy", archived)
            else:
                extract = subprocess.run(
                    ["tar", "-x", "-C", str(export_dir)],
                    input=archived.stdout,
                    check=False,
                    capture_output=True,
                )
                if extract.returncode != 0:
                    record("filesystem-export-privacy", extract)
                else:
                    record(
                        "filesystem-export-privacy",
                        _run(
                            [
                                sys.executable,
                                str(root / "scripts" / "validate_repo.py"),
                                "--root",
                                str(export_dir),
                                "--export",
                            ],
                            cwd=root,
                            env=env,
                        ),
                    )
        finally:
            shutil.rmtree(export_dir, ignore_errors=True)
        record("secret-scan-directory", _run([sys.executable, str(root / "scripts" / "secret_scan.py"), "--root", str(root), "--mode", "directory"], cwd=root, env=env))
        record("secret-scan-history", _run([sys.executable, str(root / "scripts" / "secret_scan.py"), "--root", str(root), "--mode", "history"], cwd=root, env=env))

    record("dependency-audit", _run([_tool("pip-audit") or "pip-audit"], cwd=root, env=env))
    record("license-inventory", _run([_tool("pip-licenses") or "pip-licenses", "--format=markdown"], cwd=root, env=env))
    record("distribution-build", _run([sys.executable, "-m", "build", "--outdir", str(root / "dist")], cwd=root, env=env))
    record("distribution-validation", _run([sys.executable, str(root / "scripts" / "validate_dist.py"), "--dist", str(root / "dist")], cwd=root, env=env))
    record("installed-wheel", _run([sys.executable, str(root / "scripts" / "verify_wheel.py")], cwd=root, env=env))

    image = f"knowledge-hub-verify:{os.getpid()}"
    docker = _run(["docker", "build", "-t", image, str(root)], cwd=root, env=env)
    record("docker-image-build", docker)
    if docker.returncode == 0:
        subprocess.run(["docker", "image", "rm", "-f", image], check=False, capture_output=True, text=True)

    record("compose-e2e", _run([sys.executable, str(root / "scripts" / "e2e_compose_smoke.py")], cwd=root, env=env))
    mcp = _run(
        [sys.executable, "-m", "pytest", "--override-ini", "addopts=", "-q", "tests/integration/test_mcp.py", "tests/integration/test_upgrade_and_http.py"],
        cwd=root,
        env=env,
    )
    record("mcp-protocol", mcp)

    docs = _docs_consistent(root)
    if docs:
        _status_line("documentation-consistency", "FAILED", "; ".join(docs))
        results["documentation-consistency"] = "FAILED"
    else:
        _status_line("documentation-consistency", "PASSED")
        results["documentation-consistency"] = "PASSED"

    print("Hosted CI is not used. Live Cursor IDE verification is separate from MCP protocol checks.")
    failed_required = [name for name, status in results.items() if status == "FAILED"]
    unverified_required = []
    for name, status in results.items():
        if status != "UNVERIFIED":
            continue
        if name == "secret-scan-history" and export_mode:
            continue
        if name == "filesystem-export-privacy" and not export_mode:
            continue
        unverified_required.append(name)
    return 1 if failed_required or unverified_required else 0


if __name__ == "__main__":
    raise SystemExit(main())
