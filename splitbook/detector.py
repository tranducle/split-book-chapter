"""Chapter detection engine for digital and bookmarked PDFs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import fitz  # pymupdf

from .models import Chapter, SectionKind, SplitOptions, SplitPlan
from .patterns import (
    APPENDIX_RE,
    CHAPTER_RE,
    NUMBERED_HEADING_RE,
    PART_RE,
    classify_title,
    extract_chapter_number,
    normalize_title,
)

_KIND_PRIORITY: Dict[SectionKind, int] = {
    SectionKind.CHAPTER: 0,
    SectionKind.APPENDIX: 1,
    SectionKind.OTHER: 2,
    SectionKind.BACKMATTER: 3,
    SectionKind.FRONTMATTER: 4,
    SectionKind.PART: 5,
}


@dataclass
class _TocNode:
    orig_idx: int
    level: int
    title: str
    start_page: int  # 0-based
    kind: SectionKind
    chapter_number: Optional[str]
    parent_idx: Optional[int]
    ancestor_frontmatter: bool
    ancestor_backmatter: bool


def is_scanned_pdf(doc: fitz.Document, sample_limit: int = 10) -> bool:
    """Heuristically detect whether a PDF consists of scanned page images."""
    total = doc.page_count
    if total <= 0:
        return False

    if total <= sample_limit:
        indices = list(range(total))
    else:
        start = min(3, total - 1)
        span = max(1, total - 1 - start)
        indices = sorted({start + (i * span) // (sample_limit - 1) for i in range(sample_limit)})

    char_counts: List[int] = []
    image_pages = 0
    for idx in indices:
        page = doc[idx]
        text = page.get_text("text").strip()
        char_counts.append(len(text))
        if page.get_images(full=False):
            image_pages += 1

    char_counts.sort()
    median_chars = char_counts[len(char_counts) // 2]
    return median_chars < 30 and image_pages > len(indices) / 2


def _choose_target_level(nodes: List[_TocNode], forced_level: Optional[int]) -> int:
    if forced_level is not None:
        return max(1, forced_level)

    chapter_counts: Dict[int, int] = {}
    part_count_l1 = 0
    l2_non_backmatter = 0
    l1_count = 0

    for n in nodes:
        if n.level == 1:
            l1_count += 1
            if n.kind == SectionKind.PART:
                part_count_l1 += 1
        elif n.level == 2 and not n.ancestor_backmatter and not n.ancestor_frontmatter:
            l2_non_backmatter += 1

        if n.kind == SectionKind.CHAPTER and not n.ancestor_backmatter:
            chapter_counts[n.level] = chapter_counts.get(n.level, 0) + 1

    if chapter_counts:
        best_level, best_count = max(chapter_counts.items(), key=lambda kv: (kv[1], -kv[0]))
        if best_count >= 2:
            return best_level

    if part_count_l1 >= 2 and l2_non_backmatter > l1_count:
        return 2

    return 1


def detect_from_toc(doc: fitz.Document, options: SplitOptions) -> Optional[SplitPlan]:
    """Detect section boundaries using embedded PDF outline/bookmarks."""
    raw_toc = doc.get_toc(simple=True)
    if not raw_toc:
        return None

    total_pages = doc.page_count
    nodes: List[_TocNode] = []
    stack: List[Tuple[int, int]] = []  # (level, node_idx)

    for orig_idx, entry in enumerate(raw_toc):
        if len(entry) < 3:
            continue
        level, raw_title, page_1based = int(entry[0]), str(entry[1]), int(entry[2])
        if page_1based < 1 or page_1based > total_pages:
            continue

        title = normalize_title(raw_title)
        if not title:
            continue

        while stack and stack[-1][0] >= level:
            stack.pop()
        parent_idx = stack[-1][1] if stack else None

        parent = nodes[parent_idx] if parent_idx is not None else None
        parent_is_part = parent is not None and parent.kind == SectionKind.PART
        ancestor_fm = (
            parent is not None
            and (parent.kind == SectionKind.FRONTMATTER or parent.ancestor_frontmatter)
        )
        ancestor_bm = (
            parent is not None
            and (parent.kind == SectionKind.BACKMATTER or parent.ancestor_backmatter)
        )

        # Repair publisher TOC splits like "Part III: Routing Chapter" -> "6 IP Routing Essentials".
        if (
            parent_is_part
            and parent is not None
            and parent.title.lower().endswith("chapter")
            and re.match(r"^\d+\s+[A-Za-z]", title)
        ):
            title = f"Chapter {title}"

        kind = classify_title(title, parent_is_part=parent_is_part)
        ch_num = extract_chapter_number(title)

        node_idx = len(nodes)
        nodes.append(
            _TocNode(
                orig_idx=orig_idx,
                level=level,
                title=title,
                start_page=page_1based - 1,
                kind=kind,
                chapter_number=ch_num,
                parent_idx=parent_idx,
                ancestor_frontmatter=ancestor_fm,
                ancestor_backmatter=ancestor_bm,
            )
        )
        stack.append((level, node_idx))

    if not nodes:
        return None

    target_level = _choose_target_level(nodes, options.level)
    structural: List[_TocNode] = []
    for n in nodes:
        if n.level > target_level:
            continue
        if options.level is None and n.level > 1:
            if n.ancestor_backmatter:
                continue
            if n.ancestor_frontmatter and n.kind not in (SectionKind.CHAPTER, SectionKind.APPENDIX):
                continue
        structural.append(n)

    if not structural:
        return None

    # Sort by physical page order to fix out-of-order bookmarks (e.g. Online Elements after Index).
    structural.sort(key=lambda n: (n.start_page, _KIND_PRIORITY[n.kind], n.level, n.orig_idx))

    # Deduplicate entries landing on the exact same start page, keeping the highest-priority kind.
    deduped: List[_TocNode] = []
    for n in structural:
        if deduped and deduped[-1].start_page == n.start_page:
            continue
        deduped.append(n)

    # Compute exact inclusive page bounds across ALL structural divisions before mode filtering.
    ranged: List[Tuple[_TocNode, int, int]] = []
    for i, n in enumerate(deduped):
        start = n.start_page
        if i < len(deduped) - 1:
            end = deduped[i + 1].start_page - 1
            if options.overlap:
                end = min(total_pages - 1, deduped[i + 1].start_page)
        else:
            end = total_pages - 1

        if end >= start:
            ranged.append((n, start, end))

    if not ranged:
        return None

    has_explicit_chapters = any(n.kind == SectionKind.CHAPTER for n, _, _ in ranged)

    filtered: List[Tuple[_TocNode, int, int]] = []
    for n, start, end in ranged:
        if options.mode == "all":
            keep = True
        else:
            if n.kind == SectionKind.CHAPTER:
                keep = True
            elif n.kind == SectionKind.APPENDIX:
                keep = options.include_appendices
            elif n.kind == SectionKind.FRONTMATTER:
                keep = options.include_frontmatter
            elif n.kind == SectionKind.BACKMATTER:
                keep = options.include_backmatter
            elif n.kind == SectionKind.PART:
                keep = False
            else:  # SectionKind.OTHER (e.g. books whose chapters don't start with "Chapter N")
                keep = not has_explicit_chapters

        if keep and options.regex_filter:
            keep = bool(re.search(options.regex_filter, n.title, re.IGNORECASE))

        if keep:
            filtered.append((n, start, end))

    chapters = [
        Chapter(
            index=idx + 1,
            title=n.title,
            start_page=start,
            end_page=end,
            kind=n.kind,
            level=n.level,
            chapter_number=n.chapter_number,
            confidence=0.98,
            source="toc",
        )
        for idx, (n, start, end) in enumerate(filtered)
    ]

    warnings: List[str] = []
    if not chapters:
        warnings.append("TOC was found, but all entries were filtered out by current options.")

    return SplitPlan(
        source_pdf=doc.name or "",
        total_pages=total_pages,
        is_scanned=is_scanned_pdf(doc),
        detection_method=f"toc_L{target_level}",
        chapters=chapters,
        warnings=warnings,
    )


def _estimate_body_font_size(doc: fitz.Document, sample_limit: int = 20) -> float:
    total = doc.page_count
    if total <= 0:
        return 11.0

    step = max(1, total // sample_limit)
    sizes: List[float] = []
    for page_num in range(0, total, step):
        page_dict = doc[page_num].get_text("dict")
        for block in page_dict.get("blocks", []):
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    sz = span.get("size", 0)
                    txt = span.get("text", "").strip()
                    if sz > 0 and txt:
                        sizes.append(round(float(sz), 1))
        if len(sizes) >= 4000:
            break

    if not sizes:
        return 11.0
    sizes.sort()
    return sizes[len(sizes) // 2]


def detect_from_layout(doc: fitz.Document, options: SplitOptions) -> Optional[SplitPlan]:
    """Fallback chapter detection for digital PDFs without bookmarks using font & layout."""
    total_pages = doc.page_count
    if total_pages <= 0:
        return None

    body_size = _estimate_body_font_size(doc)
    large_thresh = body_size * 1.25
    bold_thresh = body_size * 1.15

    raw_hits: List[Tuple[int, str, SectionKind, float]] = []

    for page_num in range(total_pages):
        page = doc[page_num]
        top_cutoff = page.rect.height * 0.45
        page_dict = page.get_text("dict")

        lines_info: List[Tuple[float, float, float, bool, str]] = []
        for block in page_dict.get("blocks", []):
            if block.get("type", 0) != 0:
                continue
            for line in block.get("lines", []):
                bbox = line.get("bbox", (0, 0, 0, 0))
                if bbox[1] > top_cutoff:
                    continue
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                text = normalize_title("".join(s["text"] for s in spans))
                if not text:
                    continue
                max_sz = max(float(s.get("size", 0)) for s in spans)
                is_bold = any(
                    (s.get("flags", 0) & 16) or ("bold" in s.get("font", "").lower())
                    for s in spans
                )
                lines_info.append((float(bbox[1]), float(bbox[3]), max_sz, is_bold, text))

        lines_info.sort(key=lambda item: item[0])

        for i, (y0, y1, max_sz, is_bold, text) in enumerate(lines_info):
            if not (max_sz >= large_thresh or (is_bold and max_sz >= bold_thresh)):
                continue

            is_explicit = bool(CHAPTER_RE.match(text) or APPENDIX_RE.match(text) or PART_RE.match(text))
            is_big_numbered = bool(max_sz >= body_size * 1.35 and NUMBERED_HEADING_RE.match(text))
            if not (is_explicit or is_big_numbered):
                continue

            title = text
            # Merge subtitle line immediately below (e.g. "Chapter 1" + "Introduction").
            if i + 1 < len(lines_info):
                ny0, _, nsz, nbold, ntext = lines_info[i + 1]
                line_h = max(8.0, y1 - y0)
                if (
                    (ny0 - y1) <= line_h * 1.8
                    and (nsz >= bold_thresh or nbold)
                    and not CHAPTER_RE.match(ntext)
                    and not APPENDIX_RE.match(ntext)
                    and len(ntext.split()) <= 12
                ):
                    sep = " " if title.endswith((":", "-")) else ": "
                    if NUMBERED_HEADING_RE.match(title) or len(title.split()) > 3:
                        sep = " "
                    title = f"{title}{sep}{ntext}"

            kind = classify_title(title, parent_is_part=True if is_big_numbered else False)
            if kind == SectionKind.OTHER and is_big_numbered:
                kind = SectionKind.CHAPTER
            conf = min(0.95, 0.72 + (0.15 if max_sz >= body_size * 1.4 else 0.05))
            raw_hits.append((page_num, title, kind, conf))
            break  # One heading per page

    if not raw_hits:
        return None

    # Deduplicate consecutive hits separated by <= 1 page (e.g. split cover + start page).
    deduped: List[Tuple[int, str, SectionKind, float]] = []
    for hit in raw_hits:
        if deduped and (hit[0] - deduped[-1][0]) <= 1:
            if hit[3] > deduped[-1][3]:
                deduped[-1] = hit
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

        # Find end against next raw structural hit (including Parts).
        raw_pos = deduped.index((start, title, kind, conf))
        if raw_pos < len(deduped) - 1:
            end = deduped[raw_pos + 1][0] - 1
            if options.overlap:
                end = min(total_pages - 1, deduped[raw_pos + 1][0])
        else:
            end = total_pages - 1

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
                    source="font",
                )
            )

    if not chapters:
        return None

    return SplitPlan(
        source_pdf=doc.name or "",
        total_pages=total_pages,
        is_scanned=False,
        detection_method="font_layout",
        chapters=chapters,
    )


def detect_chapters(doc: fitz.Document, source_path: str, options: SplitOptions) -> SplitPlan:
    """Detect chapter boundaries using TOC, OCR (for scans), or font-layout fallback."""
    scanned = is_scanned_pdf(doc)

    if options.use_toc:
        toc_plan = detect_from_toc(doc, options)
        if toc_plan is not None and toc_plan.chapters:
            toc_plan.source_pdf = source_path
            toc_plan.is_scanned = scanned
            return toc_plan

    if (scanned and options.ocr != "off") or options.ocr == "always":
        from .ocr import detect_scanned_chapters

        return detect_scanned_chapters(doc, source_path, options)

    if not scanned:
        layout_plan = detect_from_layout(doc, options)
        if layout_plan is not None and layout_plan.chapters:
            layout_plan.source_pdf = source_path
            return layout_plan

    warning = (
        "No chapter boundaries detected; falling back to single complete file. "
        "Try --chapters-file, --pages, or --ocr always."
    )
    return SplitPlan(
        source_pdf=source_path,
        total_pages=doc.page_count,
        is_scanned=scanned,
        detection_method="fallback_single",
        chapters=[
            Chapter(
                index=1,
                title="Complete Document",
                start_page=0,
                end_page=max(0, doc.page_count - 1),
                kind=SectionKind.OTHER,
                level=1,
                confidence=0.5,
                source="fallback",
            )
        ],
        warnings=[warning],
    )
