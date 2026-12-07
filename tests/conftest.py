"""Pytest fixtures generating synthetic digital and scanned PDF books in memory."""

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import fitz
import pytest


def _rasterize_doc_to_scanned_pdf(src_doc: fitz.Document, dest_path: Path, dpi: int = 150) -> Path:
    """Render every page of src_doc to a PNG image and embed into a textless scanned PDF."""
    scanned = fitz.open()
    for page in src_doc:
        pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB)
        img_bytes = pix.tobytes("png")
        new_page = scanned.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(new_page.rect, stream=img_bytes)
    scanned.save(str(dest_path), deflate=True)
    scanned.close()
    return dest_path


@pytest.fixture
def l1_toc_pdf(tmp_path: Path) -> Path:
    """Digital PDF with Level-1 chapters, front/back matter, and an out-of-order bookmark."""
    pdf_path = tmp_path / "l1_toc_book.pdf"
    doc = fitz.open()
    for p in range(1, 21):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Synthetic L1 Book - Page {p}", fontsize=12)
        page.insert_text((72, 140), "Body paragraph content for testing digital detection.", fontsize=11)

    # Deliberately place "Online Elements" (page 3) AFTER "Index" (page 18) to test sorting.
    toc = [
        [1, "Cover", 1],
        [1, "Introduction", 4],
        [1, "Chapter 1: Getting Started", 5],
        [2, "1.1 Subtopic", 6],
        [1, "Chapter 2: Core Concepts", 10],
        [1, "Appendix A: Quick Reference", 15],
        [1, "Index", 18],
        [1, "Online Elements", 3],
    ]
    doc.set_toc(toc)
    doc.set_metadata({"title": "L1 Test Book", "author": "Test Author"})
    doc.save(str(pdf_path))
    doc.close()
    return pdf_path


@pytest.fixture
def part_l2_toc_pdf(tmp_path: Path) -> Path:
    """Digital PDF with Parts at L1, Chapters at L2 (including typo), and Glossary/Index A-Z."""
    pdf_path = tmp_path / "part_l2_book.pdf"
    doc = fitz.open()
    for p in range(1, 25):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Part/Chapter Book - Page {p}", fontsize=12)
        page.insert_text((72, 140), "Detailed technical content across multiple sections.", fontsize=11)

    toc = [
        [1, "Title Page", 1],
        [1, "Introduction", 2],
        [2, "About This Book", 2],
        [1, "Part I: Foundations", 4],
        [2, "Chapter 1: Switching", 4],
        [2, "Chapter 2: VLANs", 8],
        [1, "Part II: Routing Chapter", 12],
        [2, "3 IP Routing Essentials", 12],
        [2, "Chapter 4: OSPF", 16],
        [1, "Glossary", 20],
        [2, "A", 20],
        [2, "B", 21],
        [1, "Index", 22],
        [2, "A", 22],
        [2, "Z", 24],
    ]
    doc.set_toc(toc)
    doc.save(str(pdf_path))
    doc.close()
    return pdf_path


@pytest.fixture
def no_toc_font_pdf(tmp_path: Path) -> Path:
    """Digital PDF with NO TOC, large chapter headings, and prose containing trap strings."""
    pdf_path = tmp_path / "no_toc_font.pdf"
    doc = fitz.open()
    pages_spec: List[Tuple[str, str, str]] = [
        ("Chapter 1", "Foundations of Systems", "Regular body text.\nPage 1 of 10\nFigure 1.2 shows flow."),
        ("", "", "Continued body text on page 2.\n1. small inline note.\nTable 1.1 summary."),
        ("", "", "More body text on page 3.\nPage 3 of 10"),
        ("Chapter 2", "Network Architecture", "Body text in chapter 2.\nPage 4 of 10"),
        ("", "", "More chapter 2 details.\nPage 5 of 10"),
        ("Appendix A", "CLI Commands", "Reference commands.\nPage 6 of 10"),
    ]
    for h1, h2, body in pages_spec:
        page = doc.new_page(width=595, height=842)
        if h1:
            page.insert_text((72, 90), h1, fontsize=22, fontname="helv")
        if h2:
            page.insert_text((72, 120), h2, fontsize=18, fontname="helv")
        page.insert_text((72, 220), body, fontsize=11, fontname="helv")
        page.insert_text((72, 270), "Standard paragraph text repeated to ensure body median size is 11pt.", fontsize=11)

    doc.save(str(pdf_path))
    doc.close()
    return pdf_path


@pytest.fixture
def scanned_toc_pdf(tmp_path: Path) -> Path:
    """Pure image-only scanned PDF with printed TOC on page 3 and +4 page offset."""
    raw = fitz.open()
    # p.1 Cover, p.2 Title, p.3 TOC, p.4 Preface, p.5..7 Ch1 (printed 1..3),
    # p.8..10 Ch2 (printed 4..6), p.11..13 Ch3 (printed 7..9) -> offset = +4
    page_texts = [
        [(180, 300, "NETWORKING BOOK", 26)],
        [(180, 250, "Title Page", 20), (180, 290, "Second Edition", 14)],
        [
            (72, 90, "Table of Contents", 20),
            (72, 150, "Chapter 1: Foundations ............... 1", 14),
            (72, 185, "Chapter 2: Protocols ................. 4", 14),
            (72, 220, "Chapter 3: Security .................. 7", 14),
        ],
        [(72, 100, "Preface", 20), (72, 150, "Welcome to the book.", 13)],
        [(72, 95, "Chapter 1: Foundations", 22), (72, 150, "Printed page 1 content.", 13)],
        [(72, 120, "Chapter 1 continued (printed page 2).", 13)],
        [(72, 120, "Chapter 1 summary (printed page 3).", 13)],
        [(72, 95, "Chapter 2: Protocols", 22), (72, 150, "Printed page 4 content.", 13)],
        [(72, 120, "Chapter 2 continued (printed page 5).", 13)],
        [(72, 120, "Chapter 2 summary (printed page 6).", 13)],
        [(72, 95, "Chapter 3: Security", 22), (72, 150, "Printed page 7 content.", 13)],
        [(72, 120, "Chapter 3 continued (printed page 8).", 13)],
        [(72, 120, "Chapter 3 summary (printed page 9).", 13)],
    ]
    for items in page_texts:
        p = raw.new_page(width=595, height=842)
        for x, y, txt, sz in items:
            p.insert_text((x, y), txt, fontsize=sz)

    out_path = tmp_path / "scanned_with_toc.pdf"
    _rasterize_doc_to_scanned_pdf(raw, out_path, dpi=150)
    raw.close()
    return out_path


@pytest.fixture
def scanned_no_toc_pdf(tmp_path: Path) -> Path:
    """Pure image-only 6-page scanned PDF without TOC, with top chapter headings."""
    raw = fitz.open()
    spec = [
        (72, 90, "Chapter 1: Alpha Overview", 22),
        (72, 120, "Continuation of alpha section.", 13),
        (72, 120, "Summary of alpha section.", 13),
        (72, 90, "Chapter 2: Beta Deep Dive", 22),
        (72, 120, "Continuation of beta section.", 13),
        (72, 120, "Conclusion of beta section.", 13),
    ]
    for x, y, txt, sz in spec:
        p = raw.new_page(width=595, height=842)
        p.insert_text((x, y), txt, fontsize=sz)

    out_path = tmp_path / "scanned_no_toc.pdf"
    _rasterize_doc_to_scanned_pdf(raw, out_path, dpi=150)
    raw.close()
    return out_path
