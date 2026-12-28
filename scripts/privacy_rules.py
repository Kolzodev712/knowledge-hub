#!/usr/bin/env python3
"""Shared privacy rules for checkout, export, distribution, and Docker inspection."""

from __future__ import annotations

import os
from pathlib import Path

FORBIDDEN_SUFFIXES = {
    ".pdf",
    ".epub",
    ".dump",
    ".sqlite",
    ".sqlite3",
    ".db",
    ".docx",
    ".pem",
    ".key",
}
COMPRESSED_DUMP_SUFFIXES = {".sql.gz", ".dump.gz", ".sql.bz2", ".dump.bz2"}
FORBIDDEN_NAMES = {
    ".env",
    "credentials.json",
    "clients.json",
    "library-catalog.local.json",
    "sources.local.json",
    "sources.private.json",
}
ALLOWED_ENV_TEMPLATES = {".env.example", ".env.mcp.example"}
FORBIDDEN_PARTS = {
    "engineering-library",
    "private-library",
    "private-knowledge",
    "source-library",
    "pgdata",
    "postgres-data",
    "embeddings",
    "research",
    "extracted",
    "passages",
}
SKIP_PARTS = {".git", ".venv", "venv", "dist", "build", "__pycache__", ".pytest_cache"}
TEXT_SUFFIXES = {".md", ".txt", ".json", ".yml", ".yaml", ".toml", ".py", ".sql", ".html"}
ALLOWED_MARKDOWN_PREFIXES = ("demo/", "docs/", "evaluations/", "integrations/", "tests/")
DATABASE_BACKUP_NAMES = {"knowledge_hub.dump", "postgres.dump"}


def _lower_name(path: Path) -> str:
    return path.name.lower()


def is_allowed_env_template(name: str) -> bool:
    return name in ALLOWED_ENV_TEMPLATES


def is_private_env_name(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith(".env") and lowered not in {item.lower() for item in ALLOWED_ENV_TEMPLATES}


def forbidden_reason(relative: str, *, is_symlink: bool = False) -> str | None:
    """Return a redacted category reason. Do not include file contents."""
    path = Path(relative)
    lowered = _lower_name(path)
    if is_symlink:
        return f"unexpected symbolic link: {relative}"
    if any(relative.endswith(suffix) or lowered.endswith(suffix) for suffix in COMPRESSED_DUMP_SUFFIXES):
        return f"forbidden database backup: {relative}"
    if path.suffix.lower() in FORBIDDEN_SUFFIXES:
        if path.suffix.lower() in {".pem", ".key"}:
            return f"forbidden credential material: {relative}"
        if path.suffix.lower() in {".dump", ".sqlite", ".sqlite3", ".db"}:
            return f"forbidden database artifact: {relative}"
        return f"forbidden artifact: {relative}"
    if lowered in FORBIDDEN_NAMES or is_private_env_name(path.name) or lowered in DATABASE_BACKUP_NAMES:
        return f"forbidden credential or local config: {relative}"
    if lowered.endswith(".private.json") or lowered.endswith(".local.json"):
        return f"local registry must not be committed: {relative}"
    if any(part.lower() in FORBIDDEN_PARTS for part in path.parts):
        return f"forbidden private path: {relative}"
    return None


def inspect_text_secrets(relative: str, text: str) -> str | None:
    begin = "-----" + "BEGIN "
    end = "PRIVATE " + "KEY-----"
    if begin in text and end in text:
        return f"possible private key material: {relative}"
    return None


def inspect_paths(root: Path, relatives: list[str]) -> list[str]:
    problems: list[str] = []
    for relative in relatives:
        full = root / relative
        is_symlink = full.is_symlink()
        reason = forbidden_reason(relative, is_symlink=is_symlink)
        if reason:
            problems.append(reason)
            continue
        if is_symlink or not full.is_file():
            continue
        if full.suffix.lower() in TEXT_SUFFIXES:
            try:
                text = full.read_text(encoding="utf-8", errors="replace")
            except OSError:
                problems.append(f"unreadable file: {relative}")
                continue
            secret = inspect_text_secrets(relative, text)
            if secret:
                problems.append(secret)
    return problems


def git_listed_files(root: Path) -> list[str]:
    import subprocess

    result = subprocess.run(
        ["git", "ls-files", "-z", "-co", "--exclude-standard"],
        cwd=root,
        check=False,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace") or "git ls-files failed")
    return [item.decode("utf-8", errors="surrogateescape") for item in result.stdout.split(b"\0") if item]


def filesystem_files(root: Path) -> list[str]:
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        dirnames[:] = [name for name in dirnames if name not in SKIP_PARTS]
        if current.is_symlink():
            relative = current.relative_to(root).as_posix()
            if relative != ".":
                files.append(relative)
            dirnames[:] = []
            continue
        for name in filenames:
            path = current / name
            relative = path.relative_to(root).as_posix()
            files.append(relative)
        for name in list(dirnames):
            path = current / name
            if path.is_symlink():
                files.append(path.relative_to(root).as_posix())
                dirnames.remove(name)
    return files


def inspect_dockerignore(root: Path) -> list[str]:
    problems: list[str] = []
    dockerignore = root / ".dockerignore"
    if not dockerignore.is_file():
        problems.append(".dockerignore is required")
        return problems
    ignored = dockerignore.read_text(encoding="utf-8")
    required = (".env", "*.private.json", "*.pem", "*.key", "credentials.json")
    for item in required:
        if item not in ignored:
            problems.append(f".dockerignore must exclude {item}")
    return problems


def inspect_tree(root: Path, *, mode: str) -> list[str]:
    if mode == "git":
        files = git_listed_files(root)
    elif mode == "filesystem":
        files = filesystem_files(root)
    else:
        raise ValueError(f"unknown privacy inspection mode: {mode}")
    problems = inspect_paths(root, files)
    problems.extend(inspect_dockerignore(root))
    return problems
