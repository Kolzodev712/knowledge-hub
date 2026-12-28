"""Structure-aware passage segmentation."""

from __future__ import annotations

import re
from dataclasses import dataclass

from typing import Any

from knowledge_hub.extraction import ExtractionResult
from knowledge_hub.identifiers import identifier_blob

FENCE_RE = re.compile(r"^```")
DEFAULT_MAX_CHARS = 1400
DEFAULT_OVERLAP = 180


@dataclass
class PassageDraft:
    ordinal: int
    section_path: list[str]
    heading: str
    content: str
    page_start: int | None
    page_end: int | None
    printed_page_label: str | None
    content_type: str
    identifiers: str
    continuation: int = 0
    continuation_of: int | None = None


def segment_extraction(
    extraction: ExtractionResult,
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap: int = DEFAULT_OVERLAP,
    max_passages: int | None = None,
) -> list[PassageDraft]:
    if overlap < 0 or max_chars <= 0 or overlap >= max_chars:
        raise ValueError("Passage overlap must be smaller than the passage size")
    drafts: list[PassageDraft] = []
    ordinal = 0
    page_lookup = {page.page_number: page for page in extraction.pages}
    for section in extraction.sections:
        chunks = _split_text(section.text, max_chars, overlap)
        continuation_base = ordinal
        for index, chunk in enumerate(chunks):
            printed = None
            page_start, page_end = _pages_for_chunk(section, chunk, extraction)
            if page_start is not None and page_start in page_lookup:
                printed = page_lookup[page_start].printed_page_label
            drafts.append(
                PassageDraft(
                    ordinal=ordinal,
                    section_path=list(section.path),
                    heading=section.heading,
                    content=chunk,
                    page_start=page_start,
                    page_end=page_end,
                    printed_page_label=printed,
                    content_type=_content_type(chunk),
                    identifiers=identifier_blob(chunk),
                    continuation=index,
                    continuation_of=continuation_base if index else None,
                )
            )
            ordinal += 1
            if max_passages is not None and len(drafts) >= max_passages and (
                index < len(chunks) - 1 or section is not extraction.sections[-1]
            ):
                raise ValueError("Document exceeds the configured passage limit")
            if max_passages is not None and len(drafts) > max_passages:
                raise ValueError("Document exceeds the configured passage limit")
    return drafts


def _pages_for_chunk(section: Any, chunk: str, extraction: ExtractionResult) -> tuple[int | None, int | None]:
    if section.page_start is None:
        return None, None
    if section.page_end is None or section.page_start == section.page_end:
        return section.page_start, section.page_end or section.page_start
    contributing = [
        page.page_number
        for page in extraction.pages
        if section.page_start <= page.page_number <= section.page_end and chunk[:40] in page.text
    ]
    if contributing:
        return min(contributing), max(contributing)
    return section.page_start, section.page_end


def _split_text(text: str, max_chars: int, overlap: int) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    blocks = _blocks(text)
    chunks: list[str] = []
    current = ""
    for block in blocks:
        if len(block) > max_chars:
            if current:
                chunks.append(current.strip())
                current = ""
            chunks.extend(_window(block, max_chars, overlap))
            continue
        candidate = f"{current}\n\n{block}".strip() if current else block
        if current and len(candidate) > max_chars:
            chunks.append(current.strip())
            current = block
        else:
            current = candidate
    if current.strip():
        chunks.append(current.strip())
    return chunks


def _blocks(text: str) -> list[str]:
    lines = text.splitlines()
    blocks: list[str] = []
    buf: list[str] = []
    in_fence = False
    for line in lines:
        if FENCE_RE.match(line.strip()):
            in_fence = not in_fence
            buf.append(line)
            if not in_fence:
                blocks.append("\n".join(buf).strip())
                buf = []
            continue
        if in_fence:
            buf.append(line)
            continue
        if not line.strip():
            if buf:
                blocks.append("\n".join(buf).strip())
                buf = []
            continue
        buf.append(line)
    if buf:
        blocks.append("\n".join(buf).strip())
    return [block for block in blocks if block]


def _window(text: str, max_chars: int, overlap: int) -> list[str]:
    pieces: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + max_chars)
        if end < len(text):
            split_at = text.rfind(" ", start + max_chars // 2, end)
            if split_at > start:
                end = split_at
        pieces.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [piece for piece in pieces if piece]


def _content_type(text: str) -> str:
    if "```" in text or re.search(r"\bfn\s+\w+\s*\(", text):
        return "code-or-mixed"
    return "prose"
