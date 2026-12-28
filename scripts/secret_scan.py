#!/usr/bin/env python3
"""Run the pinned gitleaks scanner. Missing or failed scanners are failures."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PINNED_VERSION = "8.30.1"
ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from privacy_rules import SKIP_PARTS, filesystem_files, git_listed_files  # noqa: E402

VERSION_RE = re.compile(r"\b(\d+\.\d+\.\d+)\b")


def reported_version(text: str) -> str | None:
    match = VERSION_RE.search(text or "")
    return match.group(1) if match else None


def _binary() -> tuple[str | None, list[str]]:
    binary = shutil.which("gitleaks")
    if not binary:
        return None, ["secret scanner gitleaks is not installed"]
    version = subprocess.run([binary, "version"], check=False, capture_output=True, text=True)
    reported = (version.stdout or version.stderr or "").strip()
    if version.returncode != 0:
        return None, [f"secret scanner failed to report a version: {reported or 'unknown error'}"]
    found = reported_version(reported)
    if found != PINNED_VERSION:
        return None, [f"secret scanner version mismatch: expected {PINNED_VERSION}, got {found or reported or 'unknown'}"]
    return binary, []


def _run(command: list[str], root: Path) -> list[str]:
    result = subprocess.run(command, cwd=root, check=False, capture_output=True, text=True)
    if result.returncode == 0:
        return []
    if result.returncode == 1:
        return ["secret scanner reported a finding"]
    detail = (result.stderr or result.stdout or "unknown scanner error").strip().splitlines()
    first = detail[0] if detail else "unknown error"
    return [f"secret scanner failed to complete: {first}"]


def _scan_files(root: Path, *, filesystem: bool) -> list[Path]:
    if filesystem or not (root / ".git").exists():
        relatives = filesystem_files(root)
    else:
        try:
            relatives = git_listed_files(root)
        except RuntimeError as exc:
            raise RuntimeError(f"directory scan could not list repository files ({exc})") from exc
    files: list[Path] = []
    for relative in relatives:
        path = root / relative
        if path.is_symlink() or not path.is_file():
            continue
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        files.append(path)
    return files


def scan_directory(root: Path, *, filesystem: bool = False) -> list[str]:
    binary, problems = _binary()
    if problems:
        return problems
    assert binary is not None
    try:
        sources = _scan_files(root, filesystem=filesystem)
    except RuntimeError as exc:
        return [str(exc)]
    with tempfile.TemporaryDirectory(prefix="kh-gitleaks-") as raw:
        export = Path(raw)
        for path in sources:
            relative = path.relative_to(root)
            target = export / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target, follow_symlinks=False)
        return _run([binary, "dir", "--no-banner", "--redact", str(export)], export)


def scan_history(root: Path) -> list[str]:
    binary, problems = _binary()
    if problems:
        return problems
    assert binary is not None
    git_dir = root / ".git"
    if not git_dir.exists():
        return ["git history scan requires a Git repository"]
    return _run([binary, "git", "--no-banner", "--redact", str(root)], root)


def scan(root: Path, *, mode: str = "directory", filesystem: bool = False) -> list[str]:
    if mode == "history":
        return scan_history(root)
    return scan_directory(root, filesystem=filesystem)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--mode", choices=("directory", "history"), default="directory")
    parser.add_argument("--filesystem", action="store_true", help="Scan every file present in a source export")
    args = parser.parse_args()
    problems = scan(Path(args.root), mode=args.mode, filesystem=args.filesystem)
    if problems:
        print("Secret scanning failed:")
        for item in problems:
            print(f"  {item}")
        return 1
    label = "directory" if args.mode == "directory" else "Git history"
    print(f"Secret scanning passed with gitleaks {PINNED_VERSION} ({label}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
