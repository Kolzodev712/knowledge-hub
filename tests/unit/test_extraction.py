from pathlib import Path

import pytest

from knowledge_hub.extraction import ExtractionError, extract_document
from knowledge_hub.segmentation import segment_extraction
from tests.fixtures.pdfgen import write_scanned_pdf, write_text_pdf

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_markdown_preserves_headings() -> None:
    result = extract_document(FIXTURES / "sync.md")
    headings = [section.heading for section in result.sections]
    assert "Mutex and RwLock" in headings
    assert "Tokio select" in headings
    passages = segment_extraction(result)
    assert passages
    assert any("tokio::select!" in item.content for item in passages)


def test_repeated_markdown_headings_keep_distinct_identities(tmp_path: Path) -> None:
    path = tmp_path / "repeat.md"
    path.write_text("# Notes\n\nFirst REPEAT-HEAD-1.\n\n# Notes\n\nSecond REPEAT-HEAD-2.\n", encoding="utf-8")
    result = extract_document(path)
    paths = [tuple(section.path) for section in result.sections]
    assert len(paths) == len(set(paths))
    assert any("REPEAT-HEAD-1" in section.text for section in result.sections)
    assert any("REPEAT-HEAD-2" in section.text for section in result.sections)


def test_markdown_heading_inside_fence_is_not_a_section(tmp_path: Path) -> None:
    path = tmp_path / "fence.md"
    path.write_text("# Real\n\n```\n# Fake heading\nprint(1)\n```\n\nBody\n", encoding="utf-8")
    result = extract_document(path)
    headings = [section.heading for section in result.sections]
    assert "Fake heading" not in headings
    assert "Real" in headings


def test_pdf_keeps_page_numbers(tmp_path: Path) -> None:
    pdf = tmp_path / "sample.pdf"
    write_text_pdf(
        pdf,
        [
            "Chapter 1 page one talks about cache locality and false sharing.",
            "Chapter 1 page two continues the discussion of cache lines.",
        ],
    )
    result = extract_document(pdf)
    assert result.format == "pdf"
    assert result.page_count == 2
    passages = segment_extraction(result)
    assert passages[0].page_start == 1


def test_pdf_section_continuation_keeps_second_page(tmp_path: Path) -> None:
    pdf = tmp_path / "continuation.pdf"
    write_text_pdf(
        pdf,
        [
            "Section Alpha Heading\nSection Alpha starts on page one and continues with PAGEONEONLY.",
            "continued section text PAGE-TWO-CONT.\nSection Beta Heading\nSection B begins later on page two.",
        ],
    )
    result = extract_document(pdf)
    passages = segment_extraction(result)
    continuation = [item for item in passages if "PAGE-TWO-CONT" in item.content]
    assert continuation
    assert continuation[0].page_start == 2
    beta = [item for item in passages if "Section B begins later" in item.content]
    assert beta and beta[0].page_start == 2


def test_pdf_repeated_and_missing_headings(tmp_path: Path) -> None:
    pdf = tmp_path / "headings.pdf"
    write_text_pdf(
        pdf,
        [
            "Repeated Heading Line\nFirst body ALPHA-HEAD-1.\nRepeated Heading Line\nSecond body ALPHA-HEAD-2.",
            "No heading continuation PAGE-WITHOUT-HEADING.",
        ],
    )
    result = extract_document(pdf)
    passages = segment_extraction(result)
    assert any("ALPHA-HEAD-1" in item.content for item in passages)
    assert any("ALPHA-HEAD-2" in item.content for item in passages)
    untitled = [item for item in passages if "PAGE-WITHOUT-HEADING" in item.content]
    assert untitled
    assert untitled[0].page_start == 2


def test_pdf_same_page_sections_are_not_duplicated(tmp_path: Path) -> None:
    pdf = tmp_path / "sections.pdf"
    write_text_pdf(
        pdf,
        [
            "ALPHA SECTION\nAlpha unique sentence about valve lockout.\nBETA SECTION\nBeta unique sentence about pump priming."
        ],
    )
    result = extract_document(pdf)
    passages = segment_extraction(result)
    alpha = [item for item in passages if "ALPHA SECTION" in item.section_path or item.heading == "ALPHA SECTION"]
    beta = [item for item in passages if "BETA SECTION" in item.section_path or item.heading == "BETA SECTION"]
    assert alpha and beta
    assert all("Beta unique sentence about pump priming." not in item.content for item in alpha)
    assert all("Alpha unique sentence about valve lockout." not in item.content for item in beta)


def test_scanned_pdf_reports_limitation(tmp_path: Path) -> None:
    pdf = tmp_path / "scanned.pdf"
    write_scanned_pdf(pdf)
    with pytest.raises(ExtractionError, match="scanned|no extractable text"):
        extract_document(pdf)


def test_code_fence_not_split() -> None:
    result = extract_document(FIXTURES / "sync.md")
    passages = segment_extraction(result, max_chars=200, overlap=20)
    joined = "\n".join(item.content for item in passages)
    assert "fn lock_example" in joined
    assert any("```rust" in item.content and "lock_example" in item.content for item in passages)


def test_html_ignores_scripts(tmp_path: Path) -> None:
    path = tmp_path / "page.html"
    path.write_text(
        "<html><head><title>Manual</title><script>alert(1)</script></head>"
        "<body><h1>Safety</h1><p>Keep the guard closed.</p></body></html>",
        encoding="utf-8",
    )
    result = extract_document(path)
    assert result.format == "html"
    assert "alert" not in result.text
    assert "Keep the guard closed." in result.text


def test_unsupported_format_is_explicit(tmp_path: Path) -> None:
    path = tmp_path / "notes.xyz"
    path.write_text("nope", encoding="utf-8")
    with pytest.raises(ExtractionError, match="Unsupported format"):
        extract_document(path)


def test_docx_rejects_entity_declarations(tmp_path: Path) -> None:
    import zipfile

    path = tmp_path / "bomb.docx"
    xml = b"""<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY x "boom">]><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p></w:body></w:document>"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml)
    with pytest.raises(ExtractionError, match="entities"):
        extract_document(path)


def test_docx_rejects_zip_slip(tmp_path: Path) -> None:
    import zipfile

    path = tmp_path / "slip.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("../escape.xml", "<x/>")
        archive.writestr("word/document.xml", "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'/>")
    with pytest.raises(ExtractionError, match="unsafe path"):
        extract_document(path)
