"""Documentation lookup is excluded from the supported release."""

from __future__ import annotations

from typing import Any

from knowledge_hub.config import Settings


def documentation_lookup(
    settings: Settings,
    **_kwargs: Any,
) -> dict[str, Any]:
    return {
        "requested_version": _kwargs.get("version"),
        "resolved_version": None,
        "version_match": "UNAVAILABLE",
        "source_url": None,
        "section": None,
        "retrieved_at": None,
        "content": None,
        "limitations": [
            "External documentation fetching is excluded from the supported release.",
        ],
    }


def fetch_approved(settings: Settings, url: str) -> dict[str, str]:
    raise RuntimeError("External fetching is excluded from the supported release")
