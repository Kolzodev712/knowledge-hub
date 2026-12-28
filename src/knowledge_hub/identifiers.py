"""Identifier extraction for exact-match lexical retrieval."""

from __future__ import annotations

import re

IDENTIFIER_RE = re.compile(
    r"""
    (?:
        \bE0\d{3}\b
        |
        \b[A-Za-z_][A-Za-z0-9_]*
        (?:::<?[A-Za-z0-9_&*,\s]+>?|::<[^>]+>)+
        (?:!)?
        |
        \b[A-Za-z_][A-Za-z0-9_]*!
        |
        \b(?:Pin|Arc|Rc|Mutex|RwLock|Box|Vec|Option|Result)<[^>\n]{1,80}>
        |
        \b[A-Za-z][A-Za-z0-9]*(?:[._:/-][A-Za-z0-9][A-Za-z0-9._:/-]{0,80})+\b
        |
        \b[A-Z]{2,}[-_][A-Z0-9][-A-Z0-9]{1,40}\b
        |
        \b\d+\.\d+(?:\.\d+)+\b
    )
    """,
    re.VERBOSE,
)

TOKEN_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_:<>.&*!/-]{1,120}")


def extract_identifiers(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in IDENTIFIER_RE.finditer(text):
        value = " ".join(match.group(0).split())
        key = value.lower()
        if key not in seen:
            seen.add(key)
            found.append(value)
    return found


def identifier_blob(text: str) -> str:
    return " ".join(extract_identifiers(text))


def query_identifiers(query: str) -> list[str]:
    values = extract_identifiers(query)
    if values:
        return values
    stripped = query.strip()
    if TOKEN_RE.fullmatch(stripped) and any(ch in stripped for ch in ":<>!._/-"):
        return [stripped]
    return []
