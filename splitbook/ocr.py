"""OCR-based chapter detection for scanned PDF books using RapidOCR."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

import fitz  # pymupdf

from .models import Chapter, SectionKind, SplitOptions, SplitPlan
from .patterns import (
    APPENDIX_RE,
    CHAPTER_RE,
    NUMBERED_HEADING_RE,
    PART_RE,
    TOC_LINE_RE,
    TOC_LOOSE_CHAPTER_LINE_RE,
    TOC_PAGE_HEADER_RE,
    classify_title,
    extract_chapter_number,
    normalize_title,
)

_OCR_ENGINE = None


@dataclass
class OcrLine:
    """A single clustered horizontal line returned by RapidOCR."""

    text: str
    y_top_ratio: float
    y_bottom_ratio: float
    box_height: float
    confidence: float


@dataclass
class TocEntry:
    """Parsed printed Table of Contents entry."""

    title: str
    printed_page: int
    toc_page_idx: int
    kind: SectionKind


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is not None:
        return _OCR_ENGINE

    try:
        from rapidocr import RapidOCR
    except ImportError as exc:
        raise RuntimeError(
            "Scanned PDF OCR requires 'rapidocr' (and 'numpy'). "
            "Install with: pip install rapidocr numpy"
        ) from exc

    _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def ocr_page(
    page: fitz.Page,
    engine=None,
    dpi: int = 200,
    top_fraction: Optional[float] = None,
) -> List[OcrLine]:
    """Render a PDF page (or top crop) and return vertically clustered OCR lines."""
    import numpy as np

    if engine is None:
        engine = _get_ocr_engine()

    clip = None
    if top_fraction is not None and 0.0 < top_fraction < 1.0:
        clip = fitz.Rect(0, 0, page.rect.width, page.rect.height * top_fraction)

    pix = page.get_pixmap(dpi=dpi, clip=clip, colorspace=fitz.csRGB)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)

    res = engine(img)
    if not res or not getattr(res, "txts", None):
        return []

    boxes = res.boxes
    txts = res.txts
    scores = res.scores
    if boxes is None or len(txts) == 0:
        return []

    items = []
    heights = []
    for box, txt, score in zip(boxes, txts, scores):
        text_clean = str(txt).strip()
        if not text_clean:
            continue
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        x0 = min(xs)
        y0, y1 = min(ys), max(ys)
        h = max(1.0, y1 - y0)
        heights.append(h)
        items.append((x0, y0, y1, (y0 + y1) / 2.0, h, text_clean, float(score)))

    if not items:
        return []

    heights.sort()
    median_h = heights[len(heights) // 2]
    row_thresh = max(8.0, 0.6 * median_h)

    items.sort(key=lambda it: it[3])  # sort by vertical center
    clusters: List[List[tuple]] = []
    for it in items:
        if clusters and abs(it[3] - clusters[-1][0][3]) <= row_thresh:
            clusters[-1].append(it)
        else:
            clusters.append([it])

    img_h = float(pix.height) if pix.height else 1.0
    lines: List[OcrLine] = []
    for cluster in clusters:
        cluster.sort(key=lambda it: it[0])  # left to right
        joined = "  ".join(it[5] for it in cluster)
        y_top = min(it[1] for it in cluster)
        y_bottom = max(it[2] for it in cluster)
        avg_h = sum(it[4] for it in cluster) / len(cluster)
        avg_conf = sum(it[6] for it in cluster) / len(cluster)
        lines.append(
            OcrLine(
                text=joined,
                y_top_ratio=y_top / img_h,
                y_bottom_ratio=y_bottom / img_h,
                box_height=avg_h,
                confidence=avg_conf,
            )
        )

    return lines


def _recover_toc_line_page_number(
    page: fitz.Page,
    engine,
    ln: OcrLine,
    max_pages: int,
) -> Optional[int]:
    """Re-OCR a full-width horizontal strip of a TOC line when tiny trailing digits are missed."""
    import numpy as np

    h = page.rect.height
    w = page.rect.width
    y0 = ln.y_top_ratio * h
    y1 = ln.y_bottom_ratio * h
    pad = max(12.0, (y1 - y0) * 0.8)
    clip = fitz.Rect(0.0, max(0.0, y0 - pad), w, min(h, y1 + pad))
    pix = page.get_pixmap(dpi=250, clip=clip, colorspace=fitz.csRGB)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)

    res = engine(img)
    if not res or not getattr(res, "txts", None):
        return None
    joined = "  ".join(str(t).strip() for t in res.txts if str(t).strip())
    parsed = _parse_toc_line(joined, max_pages)
    if parsed:
        return parsed[1]
    m = re.search(r"(\d{1,4})\s*$", joined)
    if not m:
        return None
    page_num = int(m.group(1))
    if 1 <= page_num <= max_pages + 50:
        return page_num
    return None


def _parse_toc_line(text: str, max_pages: int) -> Optional[Tuple[str, int]]:
    norm = text.strip()
    if len(norm) < 4:
        return None

    m = TOC_LINE_RE.match(norm) or TOC_LOOSE_CHAPTER_LINE_RE.match(norm)
    if not m:
        return None

    raw_title = normalize_title(m.group(1).rstrip("._- "))
    try:
        page_num = int(m.group(2))
    except ValueError:
        return None

    # Reject obvious false matches like years/ISBNs or empty titles.
    if not raw_title or page_num < 1 or page_num > max_pages + 50:
        return None

    return raw_title, page_num


def _significant_words(text: str) -> List[str]:
    tokens = re.findall(r"[A-Za-zÀ-ỹ0-9]+", text.lower())
    return [t for t in tokens if len(t) >= 4 or t.isdigit()]


def _page_matches_entry(lines: List[OcrLine], entry: TocEntry) -> bool:
    joined = " ".join(normalize_title(ln.text).lower() for ln in lines)
    if not joined:
        return False

    ch_num = extract_chapter_number(entry.title)
    if ch_num and CHAPTER_RE.match(entry.title):
        if re.search(rf"\b(?:chapter|chap\.?|ch\.?|chương)\s+{re.escape(ch_num.lower())}\b", joined):
            return True

    words = _significant_words(entry.title)
    if not words:
        return False
    hits = sum(1 for w in words if w in joined)
    return hits >= max(1, (len(words) + 1) // 2)


def _calibrate_page_offset(
    doc: fitz.Document,
    engine,
    entries: List[TocEntry],
    toc_last_page: int,
) -> Tuple[int, bool]:
    """Find integer offset such that pdf_page_1based = printed_page + offset."""
    if not entries:
        return 0, False

    e0 = entries[0]
    e1 = entries[1] if len(entries) > 1 else None
    search_start = min(doc.page_count - 1, toc_last_page + 1)
    search_end = min(doc.page_count, toc_last_page + 60)

    for p0 in range(search_start, search_end):
        lines0 = ocr_page(doc[p0], engine=engine, dpi=150, top_fraction=0.35)
        if not _page_matches_entry(lines0, e0):
            continue

        offset = (p0 + 1) - e0.printed_page
        if e1 is None:
            return offset, True

        p1 = (e1.printed_page - 1) + offset
        if 0 <= p1 < doc.page_count and p1 > p0:
            lines1 = ocr_page(doc[p1], engine=engine, dpi=150, top_fraction=0.35)
            if _page_matches_entry(lines1, e1):
                return offset, True

    # Conservative fallback: place first TOC entry right after TOC pages.
    fallback_offset = max(0, (toc_last_page + 2) - e0.printed_page)
    return fallback_offset, False


def detect_from_scanned_toc(
    doc: fitz.Document,
    engine,
    options: SplitOptions,
) -> Optional[SplitPlan]:
    """Scan initial pages of a scanned PDF for printed Table of Contents & calibrate page offset."""
    scan_limit = min(options.toc_scan_pages, doc.page_count)
    toc_entries: List[TocEntry] = []
    toc_started = False
    non_toc_streak = 0
    toc_last_page = 0

    for page_idx in range(scan_limit):
        lines = ocr_page(doc[page_idx], engine=engine, dpi=200)
        has_header = any(TOC_PAGE_HEADER_RE.match(normalize_title(ln.text)) for ln in lines)
        parsed_on_page: List[Tuple[str, int]] = []
        missing_page_lines: List[OcrLine] = []
        for ln in lines:
            parsed = _parse_toc_line(ln.text, doc.page_count)
            if parsed:
                parsed_on_page.append(parsed)
            else:
                norm = normalize_title(ln.text)
                if CHAPTER_RE.match(norm) or APPENDIX_RE.match(norm) or PART_RE.match(norm):
                    missing_page_lines.append(ln)

        is_toc_page = has_header or len(parsed_on_page) >= 3
        if is_toc_page:
            for ln in missing_page_lines:
                recovered_pg = _recover_toc_line_page_number(
                    doc[page_idx], engine, ln, doc.page_count
                )
                if recovered_pg is not None:
                    title_clean = normalize_title(ln.text).rstrip("._- ")
                    parsed_on_page.append((title_clean, recovered_pg))

            toc_started = True
            non_toc_streak = 0
            toc_last_page = page_idx
            for title, printed_pg in parsed_on_page:
                kind = classify_title(title, parent_is_part=True)
                toc_entries.append(
                    TocEntry(
                        title=title,
                        printed_page=printed_pg,
                        toc_page_idx=page_idx,
                        kind=kind,
                    )
                )
        elif toc_started:
            non_toc_streak += 1
            if non_toc_streak >= 2:
                break

    if len(toc_entries) < 2:
        return None

    has_explicit_chapters = sum(1 for e in toc_entries if e.kind == SectionKind.CHAPTER) >= 2
    if options.mode == "chapters" and has_explicit_chapters:
        filtered_entries = [
            e
            for e in toc_entries
            if e.kind == SectionKind.CHAPTER
            or (e.kind == SectionKind.APPENDIX and options.include_appendices)
            or (e.kind == SectionKind.FRONTMATTER and options.include_frontmatter)
            or (e.kind == SectionKind.BACKMATTER and options.include_backmatter)
        ]
    else:
        filtered_entries = list(toc_entries)

    if options.regex_filter:
        filtered_entries = [
            e for e in filtered_entries if re.search(options.regex_filter, e.title, re.IGNORECASE)
        ]

    if not filtered_entries:
        return None

    warnings: List[str] = []
    if options.page_offset is not None:
        offset = options.page_offset
        calibrated = True
    else:
        offset, calibrated = _calibrate_page_offset(doc, engine, filtered_entries, toc_last_page)
        if not calibrated:
            warnings.append(
                f"Could not verify scanned page offset automatically; estimated offset={offset}. "
                "Preview with --dry-run and pass --page-offset N or edit --export-plan if needed."
            )

    mapped: List[Tuple[TocEntry, int]] = []
    for e in filtered_entries:
        p0 = (e.printed_page - 1) + offset
        if 0 <= p0 < doc.page_count:
            mapped.append((e, p0))

    if not mapped:
        return None

    mapped.sort(key=lambda pair: pair[1])
    deduped: List[Tuple[TocEntry, int]] = []
    for e, p0 in mapped:
        if deduped and deduped[-1][1] == p0:
            continue
        deduped.append((e, p0))

    chapters: List[Chapter] = []
    for idx, (entry, start) in enumerate(deduped):
        if idx < len(deduped) - 1:
            end = deduped[idx + 1][1] - 1
            if options.overlap:
                end = min(doc.page_count - 1, deduped[idx + 1][1])
        else:
            end = doc.page_count - 1

        if end >= start:
            chapters.append(
                Chapter(
                    index=len(chapters) + 1,
                    title=entry.title,
                    start_page=start,
                    end_page=end,
                    kind=entry.kind,
                    level=1,
                    chapter_number=extract_chapter_number(entry.title),
                    confidence=0.9 if calibrated else 0.65,
                    source="ocr_toc",
                )
            )

    if not chapters:
        return None

    return SplitPlan(
        source_pdf=doc.name or "",
        total_pages=doc.page_count,
        is_scanned=True,
        detection_method="ocr_toc",
        page_offset=offset,
        chapters=chapters,
        warnings=warnings,
    )


def detect_from_scanned_headers(
    doc: fitz.Document,
    engine,
    options: SplitOptions,
) -> Optional[SplitPlan]:
    """Scan the top 30% of every page in a scanned book for chapter headings."""
    hits: List[Tuple[int, str, SectionKind, float]] = []

    for page_idx in range(doc.page_count):
        lines = ocr_page(doc[page_idx], engine=engine, dpi=150, top_fraction=0.30)
        if not lines:
            continue

        for i, ln in enumerate(lines):
            norm = normalize_title(ln.text)
            if not (CHAPTER_RE.match(norm) or APPENDIX_RE.match(norm) or PART_RE.match(norm)):
                continue

            title = norm
            if i + 1 < len(lines):
                nxt = normalize_title(lines[i + 1].text)
                if (
                    nxt
                    and not CHAPTER_RE.match(nxt)
                    and not APPENDIX_RE.match(nxt)
                    and len(nxt.split()) <= 10
                    and abs(lines[i + 1].y_top_ratio - ln.y_top_ratio) <= 0.08
                ):
                    sep = " " if title.endswith((":", "-")) else ": "
                    title = f"{title}{sep}{nxt}"

            kind = classify_title(title)
            hits.append((page_idx, title, kind, min(0.95, ln.confidence)))
            break

    if not hits:
        return None

    deduped: List[Tuple[int, str, SectionKind, float]] = []
    for hit in hits:
        if deduped and (hit[0] - deduped[-1][0]) <= 1:
            continue
        deduped.append(hit)

    chapters: List[Chapter] = []
    for idx, (start, title, kind, conf) in enumerate(deduped):
        if options.mode == "chapters" and kind == SectionKind.PART:
            continue
        if options.mode == "chapters" and kind == SectionKind.APPENDIX and not options.include_appendices:
            continue
        if options.regex_filter and not re.search(options.regex_filter, title, re.IGNORECASE):
            continue

        end = deduped[idx + 1][0] - 1 if idx < len(deduped) - 1 else doc.page_count - 1
        if options.overlap and idx < len(deduped) - 1:
            end = min(doc.page_count - 1, deduped[idx + 1][0])

        if end >= start:
            chapters.append(
                Chapter(
                    index=len(chapters) + 1,
                    title=title,
                    start_page=start,
                    end_page=end,
                    kind=kind,
                    level=1,
                    chapter_number=extract_chapter_number(title),
                    confidence=conf,
                    source="ocr_header",
                )
            )

    if not chapters:
        return None

    return SplitPlan(
        source_pdf=doc.name or "",
        total_pages=doc.page_count,
        is_scanned=True,
        detection_method="ocr_header",
        chapters=chapters,
    )


def detect_scanned_chapters(
    doc: fitz.Document,
    source_path: str,
    options: SplitOptions,
) -> SplitPlan:
    """Two-tier OCR chapter detection for scanned PDFs."""
    engine = _get_ocr_engine()

    toc_plan = detect_from_scanned_toc(doc, engine, options)
    if toc_plan is not None and toc_plan.chapters:
        toc_plan.source_pdf = source_path
        return toc_plan

    if options.ocr_scan_all or doc.page_count <= 60:
        header_plan = detect_from_scanned_headers(doc, engine, options)
        if header_plan is not None and header_plan.chapters:
            header_plan.source_pdf = source_path
            return header_plan

    warning = (
        f"Scanned PDF detected ({doc.page_count} pages), no printed TOC found in first "
        f"{min(options.toc_scan_pages, doc.page_count)} pages. "
        "Use --ocr-scan-all to OCR top headers of all pages, or provide --chapters-file / --pages."
    )
    return SplitPlan(
        source_pdf=source_path,
        total_pages=doc.page_count,
        is_scanned=True,
        detection_method="ocr_fallback_single",
        chapters=[
            Chapter(
                index=1,
                title="Complete Document",
                start_page=0,
                end_page=max(0, doc.page_count - 1),
                kind=SectionKind.OTHER,
                level=1,
                confidence=0.3,
                source="fallback",
            )
        ],
        warnings=[warning],
    )
