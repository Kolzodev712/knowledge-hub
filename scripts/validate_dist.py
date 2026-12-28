#!/usr/bin/env python3
"""Validate wheel and source-distribution contents against an explicit allowlist."""

from __future__ import annotations

import argparse
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from privacy_rules import forbidden_reason  # noqa: E402

RUNTIME_CONFIG = {
    "authoritative-sources.json",
    "clients.example.json",
    "domains.json",
    "retrieval-policy.example.json",
    "sources.example.json",
}
RUNTIME_MIGRATIONS = {
    "001_schema.sql",
    "002_privileges.sql",
    "003_admin_reads.sql",
    "004_collections_policy.sql",
    "005_privileges.sql",
    "006_release_hardening.sql",
    "007_version_lifecycle.sql",
}
SDIST_TOPLEVEL = {
    "LICENSE",
    "MANIFEST.in",
    "README.md",
    "pyproject.toml",
    "setup.cfg",
    "PKG-INFO",
}
WHEEL_PACKAGE_FILES = {
    "knowledge_hub/__init__.py",
    "knowledge_hub/__main__.py",
    "knowledge_hub/access.py",
    "knowledge_hub/cli.py",
    "knowledge_hub/collections.py",
    "knowledge_hub/config.py",
    "knowledge_hub/db.py",
    "knowledge_hub/diagnostics.py",
    "knowledge_hub/documentation.py",
    "knowledge_hub/evaluation.py",
    "knowledge_hub/extract_worker.py",
    "knowledge_hub/extraction.py",
    "knowledge_hub/identifiers.py",
    "knowledge_hub/ingestion.py",
    "knowledge_hub/lifecycle.py",
    "knowledge_hub/mcp_server.py",
    "knowledge_hub/migrate.py",
    "knowledge_hub/permissions.py",
    "knowledge_hub/privacy.py",
    "knowledge_hub/py.typed",
    "knowledge_hub/retrieval.py",
    "knowledge_hub/segmentation.py",
    "knowledge_hub/sources.py",
    "knowledge_hub/status.py",
    "knowledge_hub/versions.py",
    "knowledge_hub/resources/README.md",
    "knowledge_hub/resources/__init__.py",
}


def _forbidden_name(name: str) -> str | None:
    return forbidden_reason(name)


def inspect_wheel(path: Path) -> list[str]:
    problems: list[str] = []
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if not name.endswith("/")]
        symlink_names = [
            info.filename
            for info in archive.infolist()
            if (info.external_attr >> 16) & 0o170000 == 0o120000
        ]
    required = set(WHEEL_PACKAGE_FILES)
    required.update(f"knowledge_hub/resources/config/{item}" for item in RUNTIME_CONFIG)
    required.update(f"knowledge_hub/resources/migrations/{item}" for item in RUNTIME_MIGRATIONS)
    present = set(names)
    missing = sorted(required - present)
    if missing:
        problems.append(f"{path.name} missing required files: {missing}")
    for name in names:
        reason = _forbidden_name(name)
        if reason:
            problems.append(f"{path.name}: {reason}")
            continue
        if name in symlink_names:
            problems.append(f"{path.name}: unexpected symbolic link: {name}")
            continue
        if name.startswith("knowledge_hub-") and ".dist-info/" in name:
            continue
        if name not in required:
            problems.append(f"{path.name} unexpected distribution content: {name}")
    return problems


def inspect_sdist(path: Path) -> list[str]:
    problems: list[str] = []
    with tarfile.open(path) as archive:
        members = [item for item in archive.getmembers() if item.isfile() or item.issym() or item.islnk()]
    names = [item.name for item in members]
    required_suffixes = [f"src/knowledge_hub/resources/config/{item}" for item in RUNTIME_CONFIG]
    required_suffixes.extend(f"src/knowledge_hub/resources/migrations/{item}" for item in RUNTIME_MIGRATIONS)
    for suffix in required_suffixes:
        if not any(name.endswith(suffix) for name in names):
            problems.append(f"{path.name} missing {suffix}")
    allowed_package = set(WHEEL_PACKAGE_FILES)
    allowed_package.update(f"knowledge_hub/resources/config/{item}" for item in RUNTIME_CONFIG)
    allowed_package.update(f"knowledge_hub/resources/migrations/{item}" for item in RUNTIME_MIGRATIONS)
    for item in members:
        name = item.name
        if item.issym() or item.islnk():
            problems.append(f"{path.name}: unexpected symbolic link: {name}")
            continue
        reason = _forbidden_name(name)
        if reason:
            problems.append(f"{path.name}: {reason}")
            continue
        parts = Path(name).parts
        relative = "/".join(parts[1:]) if parts else name
        if relative in SDIST_TOPLEVEL or relative.startswith("src/knowledge_hub.egg-info/"):
            continue
        if relative.startswith("src/"):
            package_relative = relative[len("src/") :]
            if package_relative not in allowed_package:
                problems.append(f"{path.name} unexpected distribution content: {name}")
            continue
        problems.append(f"{path.name} unexpected distribution content: {name}")
    return problems


def inspect_dist(dist: Path) -> list[str]:
    problems: list[str] = []
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    if not wheels:
        problems.append("wheel is required in dist/")
    if not sdists:
        problems.append("source distribution is required in dist/")
    for wheel in wheels:
        problems.extend(inspect_wheel(wheel))
    for sdist in sdists:
        problems.extend(inspect_sdist(sdist))
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", default=str(ROOT / "dist"))
    args = parser.parse_args()
    problems = inspect_dist(Path(args.dist))
    if problems:
        print("Distribution privacy validation failed:")
        for item in problems:
            print(f"  {item}")
        return 1
    print("Distribution privacy validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
