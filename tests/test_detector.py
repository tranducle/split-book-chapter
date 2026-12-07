"""Unit tests for chapter detection on digital PDFs (TOC & font-layout fallback)."""

from __future__ import annotations

from pathlib import Path

import fitz

from splitbook.detector import detect_chapters, is_scanned_pdf
from splitbook.models import SectionKind, SplitOptions


def test_is_scanned_pdf_distinguishes_digital_and_scanned(
    l1_toc_pdf: Path, scanned_toc_pdf: Path
):
    with fitz.open(str(l1_toc_pdf)) as digital_doc:
        assert is_scanned_pdf(digital_doc) is False
    with fitz.open(str(scanned_toc_pdf)) as scanned_doc:
        assert is_scanned_pdf(scanned_doc) is True


def test_l1_toc_handles_out_of_order_and_mode_filtering(l1_toc_pdf: Path):
    with fitz.open(str(l1_toc_pdf)) as doc:
        plan = detect_chapters(doc, str(l1_toc_pdf), SplitOptions())

    assert plan.detection_method == "toc_L1"
    assert [c.title for c in plan.chapters] == [
        "Chapter 1: Getting Started",
        "Chapter 2: Core Concepts",
        "Appendix A: Quick Reference",
    ]
    # 0-based inclusive bounds: Ch1=p5..9, Ch2=p10..14, AppA=p15..17 (before Index at p18)
    assert [(c.start_page + 1, c.end_page + 1) for c in plan.chapters] == [
        (5, 9),
        (10, 14),
        (15, 17),
    ]

    with fitz.open(str(l1_toc_pdf)) as doc:
        all_plan = detect_chapters(doc, str(l1_toc_pdf), SplitOptions(mode="all"))

    assert [c.title for c in all_plan.chapters] == [
        "Cover",
        "Online Elements",
        "Introduction",
        "Chapter 1: Getting Started",
        "Chapter 2: Core Concepts",
        "Appendix A: Quick Reference",
        "Index",
    ]
    # Online Elements (p3) must sit cleanly between Cover (1..2) and Introduction (4..4)
    assert [(c.start_page + 1, c.end_page + 1) for c in all_plan.chapters] == [
        (1, 2),
        (3, 3),
        (4, 4),
        (5, 9),
        (10, 14),
        (15, 17),
        (18, 20),
    ]


def test_part_l2_toc_excludes_glossary_az_and_fixes_part_chapter_typo(part_l2_toc_pdf: Path):
    with fitz.open(str(part_l2_toc_pdf)) as doc:
        plan = detect_chapters(doc, str(part_l2_toc_pdf), SplitOptions())

    assert plan.detection_method == "toc_L2"
    assert [c.title for c in plan.chapters] == [
        "Chapter 1: Switching",
        "Chapter 2: VLANs",
        "Chapter 3 IP Routing Essentials",
        "Chapter 4: OSPF",
    ]
    # Chapter 4 must end at p19 (right before Glossary at p20)
    assert [(c.start_page + 1, c.end_page + 1) for c in plan.chapters] == [
        (4, 7),
        (8, 11),
        (12, 15),
        (16, 19),
    ]


def test_regex_and_overlap_options(l1_toc_pdf: Path):
    with fitz.open(str(l1_toc_pdf)) as doc:
        plan = detect_chapters(
            doc,
            str(l1_toc_pdf),
            SplitOptions(regex_filter=r"Core|Appendix", overlap=True),
        )

    assert len(plan.chapters) == 2
    # Overlap extends Ch2 (10..14) to include p15, and Appendix A (15..17) to include p18.
    assert [(c.start_page + 1, c.end_page + 1) for c in plan.chapters] == [
        (10, 15),
        (15, 18),
    ]


def test_font_layout_fallback_without_false_positives(no_toc_font_pdf: Path):
    with fitz.open(str(no_toc_font_pdf)) as doc:
        plan = detect_chapters(doc, str(no_toc_font_pdf), SplitOptions())

    assert plan.detection_method == "font_layout"
    assert len(plan.chapters) == 3
    assert [c.kind for c in plan.chapters] == [
        SectionKind.CHAPTER,
        SectionKind.CHAPTER,
        SectionKind.APPENDIX,
    ]
    assert "Foundations" in plan.chapters[0].title
    assert [(c.start_page + 1, c.end_page + 1) for c in plan.chapters] == [
        (1, 3),
        (4, 5),
        (6, 6),
    ]
