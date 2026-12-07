"""PDF slicing, metadata preservation, image compression, and manual plan parsers."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import fitz  # pymupdf

from .models import Chapter, SectionKind, SplitOptions, SplitPlan, SplitResult
from .patterns import classify_title, extract_chapter_number, normalize_title, sanitize_filename


def open_pdf(file_path: Path, password: Optional[str] = None) -> fitz.Document:
    """Open and authenticate a PDF document."""
    if not file_path.exists():
        raise FileNotFoundError(f"PDF file not found: {file_path}")
    if not file_path.is_file():
        raise ValueError(f"Path is not a file: {file_path}")
    if file_path.suffix.lower() != ".pdf":
        raise ValueError(f"Expected a .pdf file, got: {file_path.name}")
    if file_path.stat().st_size == 0:
        raise ValueError(f"PDF file is empty: {file_path}")

    doc = fitz.open(str(file_path))
    if doc.page_count <= 0:
        doc.close()
        raise ValueError(f"PDF contains no pages: {file_path}")

    if doc.is_encrypted:
        if not password:
            doc.close()
            raise ValueError(f"PDF is encrypted; provide --password for {file_path.name}")
        if not doc.authenticate(password):
            doc.close()
            raise ValueError(f"Incorrect password for encrypted PDF: {file_path.name}")

    return doc


def parse_manual_pages(spec: str, total_pages: int) -> List[Chapter]:
    """Parse 1-based inclusive ranges like '1-20,21-50,51-80' into Chapter objects."""
    chapters: List[Chapter] = []
    parts = [p.strip() for p in spec.split(",") if p.strip()]
    if not parts:
        raise ValueError("Empty --pages specification")

    for idx, part in enumerate(parts, start=1):
        m = re.match(r"^(\d+)(?:\s*-\s*(\d+))?$", part)
        if not m:
            raise ValueError(f"Invalid page range '{part}'; expected 'start-end' or 'page'")
        start_1 = int(m.group(1))
        end_1 = int(m.group(2)) if m.group(2) else start_1
        if start_1 < 1 or end_1 > total_pages or start_1 > end_1:
            raise ValueError(
                f"Page range '{part}' out of bounds for {total_pages}-page PDF"
            )
        chapters.append(
            Chapter(
                index=idx,
                title=f"Part_{idx}_p{start_1}-{end_1}",
                start_page=start_1 - 1,
                end_page=end_1 - 1,
                kind=SectionKind.OTHER,
                level=1,
                chapter_number=str(idx),
                confidence=1.0,
                source="manual",
            )
        )
    return chapters


def parse_chapters_file(
    file_path: Path,
    total_pages: int,
    page_offset: int = 0,
) -> List[Chapter]:
    """
    Parse a manual chapter mapping file.

    Supported line formats (comments starting with '#' and blank lines are ignored):
      - '15 | Chapter 1: Introduction'
      - '15-42 | Chapter 1: Introduction'
      - '15\tChapter 1: Introduction' or '15, Chapter 1: Introduction'
    """
    if not file_path.exists():
        raise FileNotFoundError(f"Chapters file not found: {file_path}")

    entries: List[Tuple[int, Optional[int], str]] = []
    for line_no, raw_line in enumerate(file_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        if "|" in line:
            left, title = line.split("|", 1)
        elif "\t" in line:
            left, title = line.split("\t", 1)
        elif "," in line:
            left, title = line.split(",", 1)
        else:
            raise ValueError(
                f"Invalid format at {file_path.name}:{line_no}: '{line}'. "
                "Expected '<start[-end]> | <title>'."
            )

        m = re.match(r"^\s*(\d+)(?:\s*-\s*(\d+))?\s*$", left)
        if not m:
            raise ValueError(f"Invalid page spec '{left.strip()}' at {file_path.name}:{line_no}")

        start_1 = int(m.group(1)) + page_offset
        end_1 = (int(m.group(2)) + page_offset) if m.group(2) else None
        clean_title = normalize_title(title) or f"Section {len(entries) + 1}"
        entries.append((start_1, end_1, clean_title))

    if not entries:
        raise ValueError(f"No chapter entries found in {file_path}")

    chapters: List[Chapter] = []
    for idx, (start_1, explicit_end_1, title) in enumerate(entries):
        if explicit_end_1 is not None:
            end_1 = explicit_end_1
        elif idx < len(entries) - 1:
            end_1 = entries[idx + 1][0] - 1
        else:
            end_1 = total_pages

        if start_1 < 1 or end_1 > total_pages or start_1 > end_1:
            raise ValueError(
                f"Chapter '{title}' resolved to invalid pages {start_1}-{end_1} "
                f"(PDF has {total_pages} pages, offset={page_offset})"
            )

        chapters.append(
            Chapter(
                index=idx + 1,
                title=title,
                start_page=start_1 - 1,
                end_page=end_1 - 1,
                kind=classify_title(title, parent_is_part=True),
                level=1,
                chapter_number=extract_chapter_number(title) or str(idx + 1),
                confidence=1.0,
                source="manual",
            )
        )
    return chapters


def compress_large_images(
    doc: fitz.Document,
    min_bytes: int = 500_000,
    max_dim: int = 1600,
    quality: int = 82,
) -> int:
    """Recompress oversized opaque XObject images inside a PDF to JPEG."""
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "Image compression requires Pillow. Install with: pip install Pillow"
        ) from exc

    replaced = 0
    for xref in range(1, doc.xref_length()):
        try:
            if doc.xref_get_key(xref, "Subtype")[1] != "/Image":
                continue
            if doc.xref_get_key(xref, "SMask")[1] != "null":
                continue
            if doc.xref_get_key(xref, "Mask")[1] != "null":
                continue

            raw = doc.xref_stream_raw(xref)
            if not raw or len(raw) < min_bytes:
                continue

            pix = fitz.Pixmap(doc, xref)
            if pix.colorspace and pix.colorspace.n > 3:
                pix = fitz.Pixmap(fitz.csRGB, pix)
            if pix.alpha:
                pix = fitz.Pixmap(pix, 0)

            mode = "L" if (pix.colorspace and pix.colorspace.n == 1) else "RGB"
            if mode == "L" and pix.n != 1:
                pix = fitz.Pixmap(fitz.csRGB, pix)
                mode = "RGB"

            pil_img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
            if max(pil_img.size) > max_dim:
                pil_img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            buf = io.BytesIO()
            pil_img.save(buf, format="JPEG", quality=quality, optimize=True)
            jpeg_bytes = buf.getvalue()

            if len(jpeg_bytes) < len(raw):
                doc.update_stream(xref, jpeg_bytes, compress=False)
                doc.xref_set_key(xref, "Filter", "/DCTDecode")
                doc.xref_set_key(
                    xref,
                    "ColorSpace",
                    "/DeviceGray" if mode == "L" else "/DeviceRGB",
                )
                doc.xref_set_key(xref, "BitsPerComponent", "8")
                doc.xref_set_key(xref, "Width", str(pil_img.width))
                doc.xref_set_key(xref, "Height", str(pil_img.height))
                doc.xref_set_key(xref, "DecodeParms", "null")
                replaced += 1
        except Exception:
            continue

    return replaced


def _build_output_filename(
    chapter: Chapter,
    template: str,
    used_names: Dict[str, int],
) -> str:
    safe_title = sanitize_filename(chapter.title, max_len=85)
    rendered = template.format(
        index=chapter.index,
        chapter_number=chapter.chapter_number or str(chapter.index),
        title=safe_title,
        start_page=chapter.start_page + 1,
        end_page=chapter.end_page + 1,
    )
    if not rendered.lower().endswith(".pdf"):
        rendered = f"{rendered}.pdf"

    filename = sanitize_filename(rendered, max_len=110)
    key = filename.lower()
    if key in used_names:
        used_names[key] += 1
        stem = filename[:-4]
        filename = f"{stem}_{used_names[key]}.pdf"
    else:
        used_names[key] = 1
    return filename


def split_pdf(
    source_path: Path,
    output_dir: Path,
    plan: SplitPlan,
    options: SplitOptions,
) -> SplitResult:
    """Slice source_path according to plan and write individual chapter PDFs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    resolved_out_dir = output_dir.resolve()

    src_doc = open_pdf(source_path, password=options.password)
    output_files: List[Path] = []
    total_bytes = 0
    used_names: Dict[str, int] = {}

    try:
        orig_meta = src_doc.metadata or {}
        book_title = orig_meta.get("title") or source_path.stem

        for chapter in plan.chapters:
            if chapter.start_page < 0 or chapter.end_page >= src_doc.page_count:
                raise ValueError(
                    f"Invalid bounds {chapter.start_page + 1}-{chapter.end_page + 1} "
                    f"for '{chapter.title}' (PDF pages: {src_doc.page_count})"
                )
            if chapter.start_page > chapter.end_page:
                raise ValueError(
                    f"Reversed bounds {chapter.start_page + 1}-{chapter.end_page + 1} "
                    f"for '{chapter.title}'"
                )

            filename = _build_output_filename(chapter, options.filename_template, used_names)
            out_path = (output_dir / filename).resolve()
            if not out_path.is_relative_to(resolved_out_dir):
                raise ValueError(f"Unsafe output path outside target directory: {out_path}")

            out_doc = fitz.open()
            try:
                out_doc.insert_pdf(
                    src_doc,
                    from_page=chapter.start_page,
                    to_page=chapter.end_page,
                )
                if options.compress_images:
                    compress_large_images(
                        out_doc,
                        min_bytes=options.min_image_bytes,
                        max_dim=options.image_max_dim,
                        quality=options.image_quality,
                    )

                out_doc.set_metadata(
                    {
                        "title": chapter.title,
                        "author": orig_meta.get("author", ""),
                        "subject": f"{chapter.title} — {book_title}",
                        "creator": orig_meta.get("creator", "splitbook"),
                        "producer": "splitbook v2.0",
                        "keywords": (
                            f"chapter, pages {chapter.start_page + 1}-{chapter.end_page + 1}, "
                            f"{chapter.source}"
                        ),
                    }
                )
                out_doc.save(str(out_path), garbage=4, deflate=True, clean=True)
            finally:
                out_doc.close()

            output_files.append(out_path)
            total_bytes += out_path.stat().st_size
    finally:
        src_doc.close()

    return SplitResult(
        source_pdf=str(source_path),
        output_dir=str(output_dir),
        plan=plan,
        output_files=output_files,
        total_output_bytes=total_bytes,
    )
