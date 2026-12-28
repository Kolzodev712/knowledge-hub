"""Isolated extraction worker used to enforce timeouts."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from knowledge_hub.extraction import ExtractionError, extract_document


def _limit_resources() -> None:
    try:
        import resource
    except ImportError:
        return
    memory_mb = int(os.environ.get("KNOWLEDGE_EXTRACT_MEMORY_MB", "512"))
    if memory_mb > 0:
        limit = memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 1:
        print(json.dumps({"error": "path required"}))
        return 2
    _limit_resources()
    path = Path(args[0])
    max_pages = int(args[1]) if len(args) > 1 else None
    try:
        result = extract_document(path, max_pages=max_pages)
    except ExtractionError as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    payload = {
        "format": result.format,
        "pages": [asdict(page) for page in result.pages],
        "sections": [asdict(section) for section in result.sections],
        "text": result.text,
        "quality": result.quality,
        "limitations": result.limitations,
        "page_count": result.page_count,
        "sha256": result.sha256,
        "extraction_version": result.extraction_version,
        "embedded_metadata": result.embedded_metadata,
    }
    print(json.dumps(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
