"""Unit and CLI tests for splitting, filename sanitization, plans, and manual inputs."""

from __future__ import annotations

import io
import random
import shutil
from pathlib import Path

import fitz
from PIL import Image

from splitbook.cli import main as cli_main
from splitbook.detector import detect_chapters
from splitbook.models import Chapter, SectionKind, SplitOptions, SplitPlan
from splitbook.patterns import sanitize_filename
from splitbook.splitter import parse_chapters_file, parse_manual_pages, split_pdf


def test_sanitize_filename_windows_and_unicode():
    assert sanitize_filename("CON") == "_CON"
    assert sanitize_filename("nul.pdf") == "_nul.pdf"
    assert sanitize_filename('Ch 1: A/B <Test>?*"|') == "Ch 1_ A_B _Test"
    assert sanitize_filename("Chương 1: Tổng quan mạng") == "Chương 1_ Tổng quan mạng"
    assert len(sanitize_filename("A" * 150 + ".pdf", max_len=80)) <= 80


def test_split_pdf_preserves_page_counts_and_metadata(l1_toc_pdf: Path, tmp_path: Path):
    out_dir = tmp_path / "out_l1"
    options = SplitOptions()
    with fitz.open(str(l1_toc_pdf)) as doc:
        plan = detect_chapters(doc, str(l1_toc_pdf), options)

    result = split_pdf(l1_toc_pdf, out_dir, plan, options)
    assert len(result.output_files) == 3

    expected_counts = [5, 5, 3]
    for path, expected_pages, ch in zip(result.output_files, expected_counts, plan.chapters):
        assert path.exists()
        with fitz.open(str(path)) as out_doc:
            assert out_doc.page_count == expected_pages
            assert out_doc.metadata["title"] == ch.title
            assert out_doc.metadata["author"] == "Test Author"


def test_plan_json_roundtrip_and_from_plan_cli(l1_toc_pdf: Path, tmp_path: Path):
    plan_path = tmp_path / "plan.json"
    out_dir = tmp_path / "from_plan_out"

    rc = cli_main(["inspect", str(l1_toc_pdf), "--export-plan", str(plan_path)])
    assert rc == 0
    assert plan_path.exists()

    loaded = SplitPlan.from_json(plan_path)
    assert len(loaded.chapters) == 3
    loaded.chapters[0].title = "Custom Renamed Chapter"
    loaded.to_json(plan_path)

    rc2 = cli_main(
        ["split", str(l1_toc_pdf), "--from-plan", str(plan_path), "-o", str(out_dir)]
    )
    assert rc2 == 0
    files = sorted(out_dir.glob("*.pdf"))
    assert len(files) == 3
    assert "Custom Renamed Chapter" in files[0].name


def test_chapters_file_and_manual_pages_parsers(tmp_path: Path):
    ch_file = tmp_path / "chapters.txt"
    ch_file.write_text(
        "# Comment line\n1 | Chapter 1: Intro\n10 | Chapter 2: Core\n",
        encoding="utf-8",
    )
    chapters = parse_chapters_file(ch_file, total_pages=30, page_offset=4)
    assert [(c.start_page + 1, c.end_page + 1) for c in chapters] == [(5, 13), (14, 30)]

    manual = parse_manual_pages("1-5, 6-12, 13", total_pages=20)
    assert [(c.start_page + 1, c.end_page + 1) for c in manual] == [
        (1, 5),
        (6, 12),
        (13, 13),
    ]


def test_cli_batch_directory_and_dry_run(
    l1_toc_pdf: Path, part_l2_toc_pdf: Path, tmp_path: Path
):
    in_dir = tmp_path / "books"
    in_dir.mkdir()
    shutil.copy(l1_toc_pdf, in_dir / l1_toc_pdf.name)
    shutil.copy(part_l2_toc_pdf, in_dir / part_l2_toc_pdf.name)

    out_dir = tmp_path / "batch_out"
    assert cli_main(["split", str(in_dir), "-o", str(out_dir), "--dry-run"]) == 0
    assert not out_dir.exists()

    assert cli_main(["split", str(in_dir), "-o", str(out_dir)]) == 0
    assert len(list((out_dir / l1_toc_pdf.stem).glob("*.pdf"))) == 3
    assert len(list((out_dir / part_l2_toc_pdf.stem).glob("*.pdf"))) == 4


def test_compress_large_images_reduces_bloated_xobject(tmp_path: Path):
    """Ensure --compress-images shrinks oversized opaque raster images cleanly."""
    rng = random.Random(42)
    width, height = 700, 700
    raw_rgb = rng.randbytes(width * height * 3)
    img = Image.frombytes("RGB", (width, height), raw_rgb)
    png_buf = io.BytesIO()
    img.save(png_buf, format="PNG")

    src_pdf = tmp_path / "bloated.pdf"
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(fitz.Rect(50, 50, 545, 545), stream=png_buf.getvalue())
    page.insert_text((72, 600), "Chapter 1: Heavy Image", fontsize=14)
    doc.save(str(src_pdf))
    doc.close()

    plan = SplitPlan(
        source_pdf=str(src_pdf),
        total_pages=1,
        is_scanned=False,
        detection_method="manual",
        chapters=[
            Chapter(
                index=1,
                title="Chapter 1: Heavy Image",
                start_page=0,
                end_page=0,
                kind=SectionKind.CHAPTER,
            )
        ],
    )

    uncompressed_res = split_pdf(
        src_pdf, tmp_path / "uncompressed", plan, SplitOptions(compress_images=False)
    )
    compressed_res = split_pdf(
        src_pdf, tmp_path / "compressed", plan, SplitOptions(compress_images=True)
    )

    raw_size = uncompressed_res.output_files[0].stat().st_size
    cmp_size = compressed_res.output_files[0].stat().st_size
    assert raw_size > 500_000
    assert cmp_size < raw_size * 0.5

    with fitz.open(str(compressed_res.output_files[0])) as out_doc:
        assert out_doc.page_count == 1
        _ = out_doc[0].get_pixmap(dpi=72)
