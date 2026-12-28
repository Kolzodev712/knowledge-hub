"""PDF, Markdown, text, HTML, and DOCX extraction with page and heading metadata."""

from __future__ import annotations

import hashlib
import re
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

from pypdf import PdfReader
from pypdf.errors import PdfReadError

EXTRACTION_VERSION = "extract-3"
INDEX_VERSION = "index-4"
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
PDF_HEADING_RE = re.compile(r"^(?:chapter\s+\d+[:.\s].+|[A-Z][A-Za-z0-9 ,:'\-/]{8,80})$")
MIN_CHARS_PER_PAGE = 40
DOCX_NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
MAX_DOCX_UNCOMPRESSED_BYTES = 50_000_000
MAX_DOCX_COMPRESSION_RATIO = 100


@dataclass
class ExtractedPage:
    page_number: int
    text: str
    printed_page_label: str | None = None


@dataclass
class ExtractedSection:
    path: list[str]
    heading: str
    page_start: int | None
    page_end: int | None
    text: str


@dataclass
class ExtractionResult:
    format: str
    pages: list[ExtractedPage]
    sections: list[ExtractedSection]
    text: str
    quality: str
    limitations: list[str] = field(default_factory=list)
    page_count: int = 0
    sha256: str = ""
    extraction_version: str = EXTRACTION_VERSION
    embedded_metadata: dict[str, str] = field(default_factory=dict)


class ExtractionError(RuntimeError):
    """Raised when a document cannot be extracted into usable text."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def extract_document(path: Path, *, max_pages: int | None = None) -> ExtractionResult:
    suffix = path.suffix.lower()
    digest = file_sha256(path)
    if suffix == ".pdf":
        result = _extract_pdf(path, max_pages=max_pages)
    elif suffix in {".md", ".markdown"}:
        result = _extract_markdown(path)
    elif suffix == ".txt":
        result = _extract_text(path)
    elif suffix in {".html", ".htm"}:
        result = _extract_html(path)
    elif suffix == ".docx":
        result = _extract_docx(path)
    else:
        raise ExtractionError(f"Unsupported format: {suffix or '(none)'}")
    after = file_sha256(path)
    if after != digest:
        raise ExtractionError("Document changed during extraction")
    result.sha256 = digest
    return result


def _extract_pdf(path: Path, *, max_pages: int | None = None) -> ExtractionResult:
    try:
        reader = PdfReader(str(path))
    except (PdfReadError, OSError, ValueError) as exc:
        raise ExtractionError("PDF could not be opened") from exc
    if reader.is_encrypted:
        try:
            unlocked = reader.decrypt("")
        except Exception as exc:  # noqa: BLE001 - pypdf raises multiple types
            raise ExtractionError("Encrypted PDF cannot be extracted") from exc
        if unlocked == 0:
            raise ExtractionError("Encrypted PDF cannot be extracted")

    if max_pages is not None and len(reader.pages) > max_pages:
        raise ExtractionError("PDF exceeds the configured page limit")

    pages: list[ExtractedPage] = []
    limitations: list[str] = []
    empty_pages = 0
    labels = _page_labels(reader)
    metadata = _pdf_metadata(reader)
    for index, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001
            limitations.append(f"Page {index} extraction failed")
            text = ""
        text = _normalize_text(text)
        if len(text) < MIN_CHARS_PER_PAGE:
            empty_pages += 1
        pages.append(
            ExtractedPage(
                page_number=index,
                text=text,
                printed_page_label=labels.get(index),
            )
        )

    page_count = len(pages)
    usable = sum(len(page.text) for page in pages)
    if page_count == 0 or usable == 0:
        raise ExtractionError("PDF contains no extractable text; it may be scanned and require OCR")
    quality = "good"
    if empty_pages / max(page_count, 1) >= 0.6:
        quality = "low"
        limitations.append("Most pages have little extractable text; OCR may be required")
    elif empty_pages:
        quality = "mixed"
        limitations.append(f"{empty_pages} page(s) had little extractable text")
    limitations.append("Diagrams, images, and some mathematical notation may be omitted")

    sections = _sections_from_pages(pages)
    if all(section.heading == "document" for section in sections):
        limitations.append("PDF heading structure was unreliable; passages follow page-level sections")
    text = "\n\n".join(page.text for page in pages if page.text)
    return ExtractionResult(
        format="pdf",
        pages=pages,
        sections=sections,
        text=text,
        quality=quality,
        limitations=limitations,
        page_count=page_count,
        embedded_metadata=metadata,
    )


def _pdf_metadata(reader: PdfReader) -> dict[str, str]:
    found: dict[str, str] = {}
    info = getattr(reader, "metadata", None)
    if not info:
        return found
    mapping = {
        "title": getattr(info, "title", None),
        "author": getattr(info, "author", None),
    }
    for key, value in mapping.items():
        if value and str(value).strip():
            found[key] = str(value).strip()
    return found


def _page_labels(reader: PdfReader) -> dict[int, str]:
    labels: dict[int, str] = {}
    try:
        raw = getattr(reader, "page_labels", None)
        if not raw:
            return labels
        for index, label in enumerate(raw, start=1):
            if label and str(label) != str(index):
                labels[index] = str(label)
    except Exception:  # noqa: BLE001 - labels are optional
        return {}
    return labels


def _extract_markdown(path: Path) -> ExtractionResult:
    text = _normalize_text(path.read_text(encoding="utf-8", errors="replace"))
    if not text.strip():
        raise ExtractionError("Markdown document is empty")
    sections = _sections_from_markdown(text)
    return ExtractionResult(
        format="markdown",
        pages=[],
        sections=sections,
        text=text,
        quality="good",
        page_count=0,
    )


def _extract_text(path: Path) -> ExtractionResult:
    text = _normalize_text(path.read_text(encoding="utf-8", errors="replace"))
    if not text.strip():
        raise ExtractionError("Text document is empty")
    section = ExtractedSection(path=["document"], heading="document", page_start=None, page_end=None, text=text)
    return ExtractionResult(
        format="text",
        pages=[],
        sections=[section],
        text=text,
        quality="good",
        page_count=0,
    )


class _HTMLCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._heading: str | None = None
        self._buf: list[str] = []
        self.blocks: list[tuple[str | None, str]] = []
        self.title = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript", "iframe"}:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._flush()
            self._heading = tag
        elif tag in {"p", "li", "tr", "div", "br", "pre"}:
            self._buf.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "iframe"} and self._skip:
            self._skip -= 1
            return
        if self._skip:
            return
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            heading = " ".join("".join(self._buf).split())
            self._buf = []
            if heading:
                if tag == "title" or not self.title:
                    self.title = self.title or heading
                self.blocks.append((heading, heading))
            self._heading = None
        elif tag in {"p", "li", "pre", "table"}:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if data:
            self._buf.append(data)

    def _flush(self) -> None:
        text = " ".join("".join(self._buf).split())
        self._buf = []
        if text:
            self.blocks.append((None, text))

    def close(self) -> None:
        self._flush()
        super().close()


def _extract_html(path: Path) -> ExtractionResult:
    raw = path.read_text(encoding="utf-8", errors="replace")
    parser = _HTMLCollector()
    parser.feed(raw)
    parser.close()
    sections: list[ExtractedSection] = []
    current_heading = "document"
    current_path = ["document"]
    buf: list[str] = []

    def flush() -> None:
        body = "\n\n".join(buf).strip()
        if body:
            sections.append(
                ExtractedSection(
                    path=list(current_path),
                    heading=current_heading,
                    page_start=None,
                    page_end=None,
                    text=body,
                )
            )

    for heading, text in parser.blocks:
        if heading:
            flush()
            buf = [text]
            current_heading = heading
            current_path = [heading]
            continue
        buf.append(text)
    flush()
    text = "\n\n".join(item[1] for item in parser.blocks).strip()
    if not text:
        raise ExtractionError("HTML document contains no extractable text")
    if not sections:
        sections = [ExtractedSection(path=["document"], heading="document", page_start=None, page_end=None, text=text)]
    metadata = {"title": parser.title} if parser.title else {}
    return ExtractionResult(
        format="html",
        pages=[],
        sections=sections,
        text=text,
        quality="good",
        limitations=["Scripts and embedded instructions were ignored and not executed"],
        page_count=0,
        embedded_metadata=metadata,
    )


def _safe_docx_member(name: str) -> None:
    parts = Path(name).parts
    if name.startswith("/") or ".." in parts:
        raise ExtractionError("DOCX archive contains an unsafe path")


def _read_docx_archive(path: Path) -> tuple[bytes, dict[str, str]]:
    try:
        with zipfile.ZipFile(path) as archive:
            total = 0
            compressed = 0
            for info in archive.infolist():
                _safe_docx_member(info.filename)
                if info.flag_bits & 0x1:
                    raise ExtractionError("Encrypted DOCX archives are not supported")
                total += info.file_size
                compressed += max(info.compress_size, 1)
                if total > MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise ExtractionError("DOCX archive exceeds the uncompressed size limit")
            if compressed and total / compressed > MAX_DOCX_COMPRESSION_RATIO and total > 1_000_000:
                raise ExtractionError("DOCX archive compression ratio is too high")
            xml = archive.read("word/document.xml")
            metadata = _docx_metadata(archive)
    except ExtractionError:
        raise
    except (KeyError, zipfile.BadZipFile, OSError) as exc:
        raise ExtractionError("DOCX document could not be opened") from exc
    return xml, metadata


def _extract_docx(path: Path) -> ExtractionResult:
    xml, metadata = _read_docx_archive(path)
    lowered = xml[:4096].upper()
    if b"<!DOCTYPE" in lowered or b"<!ENTITY" in lowered:
        raise ExtractionError("DOCX XML declarations with entities are rejected")
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise ExtractionError("DOCX document XML is invalid") from exc

    sections: list[ExtractedSection] = []
    current_heading = "document"
    current_path = ["document"]
    buf: list[str] = []

    def flush() -> None:
        body = "\n\n".join(buf).strip()
        if body:
            sections.append(
                ExtractedSection(
                    path=list(current_path),
                    heading=current_heading,
                    page_start=None,
                    page_end=None,
                    text=body,
                )
            )

    for paragraph in root.findall(".//w:p", DOCX_NS):
        style = paragraph.find("./w:pPr/w:pStyle", DOCX_NS)
        style_val = style.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val") if style is not None else ""
        texts = [node.text or "" for node in paragraph.findall(".//w:t", DOCX_NS)]
        line = "".join(texts).strip()
        if not line:
            continue
        if style_val.lower().startswith("heading"):
            flush()
            buf = [line]
            current_heading = line
            current_path = [line]
            continue
        buf.append(line)
    flush()
    text = "\n\n".join(section.text for section in sections).strip()
    if not text:
        raise ExtractionError("DOCX document contains no extractable text")
    return ExtractionResult(
        format="docx",
        pages=[],
        sections=sections or [ExtractedSection(path=["document"], heading="document", page_start=None, page_end=None, text=text)],
        text=text,
        quality="good",
        limitations=["DOCX extraction preserves paragraph text and heading styles; layout may be simplified"],
        page_count=0,
        embedded_metadata=metadata,
    )


def _docx_metadata(archive: zipfile.ZipFile) -> dict[str, str]:
    found: dict[str, str] = {}
    try:
        xml = archive.read("docProps/core.xml")
    except KeyError:
        return found
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return found
    for node in root:
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in {"title", "creator"} and node.text and node.text.strip():
            found["author" if tag == "creator" else "title"] = node.text.strip()
    return found


def _sections_from_markdown(text: str) -> list[ExtractedSection]:
    lines = text.splitlines()
    sections: list[ExtractedSection] = []
    stack: list[tuple[int, str]] = []
    current_heading = "document"
    current_path = ["document"]
    buf: list[str] = []
    in_fence = False
    heading_counts: dict[tuple[str, ...], int] = {}

    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            sections.append(
                ExtractedSection(
                    path=list(current_path),
                    heading=current_heading,
                    page_start=None,
                    page_end=None,
                    text=body,
                )
            )

    for line in lines:
        if line.strip().startswith("```"):
            in_fence = not in_fence
            buf.append(line)
            continue
        match = None if in_fence else HEADING_RE.match(line)
        if match:
            flush()
            buf = [line]
            level = len(match.group(1))
            heading = match.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent = tuple(item[1] for item in stack)
            identity_key = parent + (heading,)
            heading_counts[identity_key] = heading_counts.get(identity_key, 0) + 1
            occurrence = heading_counts[identity_key]
            identity = heading if occurrence == 1 else f"{heading} ({occurrence})"
            stack.append((level, identity))
            current_heading = heading
            current_path = [item[1] for item in stack]
            continue
        buf.append(line)
    flush()
    if not sections:
        sections.append(
            ExtractedSection(path=["document"], heading="document", page_start=None, page_end=None, text=text)
        )
    return sections


def _sections_from_pages(pages: list[ExtractedPage]) -> list[ExtractedSection]:
    sections: list[ExtractedSection] = []
    current_heading = "document"
    buf: list[str] = []
    page_start: int | None = None
    page_end: int | None = None
    reliable_headings = 0

    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            sections.append(
                ExtractedSection(
                    path=[current_heading],
                    heading=current_heading,
                    page_start=page_start,
                    page_end=page_end,
                    text=body,
                )
            )

    for page in pages:
        lines = page.text.splitlines()
        page_had_heading = False
        if page_start is None:
            page_start = page.page_number
        page_end = page.page_number
        for line in lines:
            stripped = line.strip()
            if stripped and PDF_HEADING_RE.match(stripped) and len(stripped.split()) <= 12:
                flush()
                buf = [stripped]
                current_heading = stripped
                page_start = page.page_number
                page_end = page.page_number
                page_had_heading = True
                reliable_headings += 1
                continue
            buf.append(line)
        page_end = page.page_number
        if not page_had_heading and current_heading == "document":
            # Keep page-level boundaries when headings are absent.
            flush()
            buf = []
            page_start = None
            current_heading = "document"
        elif buf:
            # Split section text at page boundaries so later pages keep their own numbers.
            flush()
            buf = []
            page_start = None
    flush()
    if not sections:
        text = "\n\n".join(page.text for page in pages)
        sections.append(
            ExtractedSection(
                path=["document"],
                heading="document",
                page_start=pages[0].page_number if pages else None,
                page_end=pages[-1].page_number if pages else None,
                text=text,
            )
        )
    if reliable_headings == 0:
        # Prefer page-level passages over invented structure.
        page_sections = []
        for page in pages:
            if page.text.strip():
                page_sections.append(
                    ExtractedSection(
                        path=[f"page {page.page_number}"],
                        heading=f"page {page.page_number}",
                        page_start=page.page_number,
                        page_end=page.page_number,
                        text=page.text,
                    )
                )
        return page_sections or sections
    return sections


def _normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00ad", "")
    text = text.replace("\x00", "")
    return text.strip()
