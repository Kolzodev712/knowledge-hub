#!/usr/bin/env python3
"""Fail if private knowledge assets or secrets are present in a release context."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from privacy_rules import inspect_tree  # noqa: E402
from secret_scan import scan as secret_scan  # noqa: E402
from validate_dist import inspect_dist  # noqa: E402


def inspect_build_artifacts(root: Path) -> list[str]:
    dist = root / "dist"
    if not dist.is_dir():
        return []
    if not any(dist.glob("*.whl")) and not any(dist.glob("*.tar.gz")):
        return []
    return inspect_dist(dist)


def validate(root: Path, *, export: bool) -> list[str]:
    mode = "filesystem" if export else "git"
    if not export:
        problems = inspect_tree(root, mode="git")
    else:
        problems = inspect_tree(root, mode="filesystem")
    problems.extend(secret_scan(root, mode="directory", filesystem=export or not (root / ".git").exists()))
    problems.extend(inspect_build_artifacts(root))
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate repository or source-export privacy")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--export", action="store_true", help="Inspect a source export without Git metadata")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    try:
        problems = validate(root, export=args.export)
    except Exception as exc:  # noqa: BLE001
        if args.export:
            print(f"Export privacy validation failed: filesystem inspection could not be performed ({exc})")
        else:
            print(f"Repository privacy validation failed: Git inspection could not be performed ({exc})")
        return 1
    if problems:
        label = "Export" if args.export else "Repository"
        print(f"{label} privacy validation failed:")
        for item in problems:
            print(f"  {item}")
        return 1
    if args.export:
        print("Export privacy validation passed.")
    else:
        print("Repository privacy validation passed.")
    print("Filename checks cannot prove the absence of confidential text. Complete the manual release audit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
