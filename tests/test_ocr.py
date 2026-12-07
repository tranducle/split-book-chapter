"""Integration tests for RapidOCR scanned-book detection and page-offset calibration."""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest

pytest.importorskip("rapidocr")

from splitbook.detector import detect_chapters
from splitbook.models import SplitOptions


def test_scanned_toc_auto_detects_chapters_and_calibrates_offset(scanned_toc_pdf: Path):
    with fitz.open(str(scanned_toc_pdf)) as doc:
        plan = detect_chapters(doc, str(scanned_toc_pdf), SplitOptions())

    assert plan.is_scanned is True
    assert plan.detection_method == "ocr_toc"
    assert plan.page_offset == 4
    assert len(plan.chapters) == 3
    assert [(c.start_page + 1, c.end_page + 1) for c in plan.chapters] == [
        (5, 7),
        (8, 10),
        (11, 13),
    ]
    assert "Foundations" in plan.chapters[0].title
    assert "Protocols" in plan.chapters[1].title
    assert "Security" in plan.chapters[2].title


def test_scanned_toc_respects_manual_page_offset(scanned_toc_pdf: Path):
    with fitz.open(str(scanned_toc_pdf)) as doc:
        plan = detect_chapters(
            doc, str(scanned_toc_pdf), SplitOptions(page_offset=4)
        )

    assert plan.detection_method == "ocr_toc"
    assert plan.page_offset == 4
    assert not plan.warnings
    assert [(c.start_page + 1, c.end_page + 1) for c in plan.chapters] == [
        (5, 7),
        (8, 10),
        (11, 13),
    ]


def test_scanned_no_toc_falls_back_to_top_header_ocr(scanned_no_toc_pdf: Path):
    with fitz.open(str(scanned_no_toc_pdf)) as doc:
        plan = detect_chapters(doc, str(scanned_no_toc_pdf), SplitOptions())

    assert plan.is_scanned is True
    assert plan.detection_method == "ocr_header"
    assert len(plan.chapters) == 2
    assert [(c.start_page + 1, c.end_page + 1) for c in plan.chapters] == [
        (1, 3),
        (4, 6),
    ]
    assert "Alpha" in plan.chapters[0].title
    assert "Beta" in plan.chapters[1].title
