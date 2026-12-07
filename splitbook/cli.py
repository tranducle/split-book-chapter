"""Command-line interface for splitbook."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from .detector import detect_chapters, is_scanned_pdf
from .models import SplitOptions, SplitPlan
from .patterns import sanitize_filename
from .splitter import open_pdf, parse_chapters_file, parse_manual_pages, split_pdf


def _configure_utf8_stdio() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _add_detection_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--mode",
        choices=["chapters", "all"],
        default="chapters",
        help="chapters: export chapters (+ optional appendices); all: export all structural TOC sections",
    )
    parser.add_argument(
        "--level",
        type=int,
        default=None,
        help="Force specific TOC bookmark depth (1, 2, 3...) instead of auto-detecting",
    )
    parser.add_argument(
        "--include-frontmatter",
        action="store_true",
        help="Include frontmatter (Cover, Title, Preface, Introduction...) in chapters mode",
    )
    parser.add_argument(
        "--include-backmatter",
        action="store_true",
        help="Include backmatter (Glossary, Index, References...) in chapters mode",
    )
    parser.add_argument(
        "--no-appendices",
        action="store_true",
        help="Exclude appendices in chapters mode",
    )
    parser.add_argument(
        "--regex",
        default=None,
        help="Case-insensitive regex filter on section titles",
    )
    parser.add_argument(
        "--no-toc",
        action="store_true",
        help="Ignore embedded PDF bookmarks and use font/layout or OCR detection",
    )
    parser.add_argument(
        "--ocr",
        choices=["auto", "always", "off"],
        default="auto",
        help="OCR mode for scanned PDFs (default: auto)",
    )
    parser.add_argument(
        "--ocr-scan-all",
        action="store_true",
        help="For large scanned PDFs (>60p) without a printed TOC, OCR top 30%% of every page",
    )
    parser.add_argument(
        "--toc-scan-pages",
        type=int,
        default=25,
        help="Number of initial pages to scan for a printed TOC on scanned books (default: 25)",
    )
    parser.add_argument(
        "--page-offset",
        type=int,
        default=None,
        help="Manual offset (PDF_page - Book_printed_page) for scanned TOC or --chapters-file",
    )
    parser.add_argument(
        "--password",
        default=None,
        help="Password for encrypted PDF files",
    )


def _options_from_args(args: argparse.Namespace) -> SplitOptions:
    return SplitOptions(
        mode=args.mode,
        level=args.level,
        include_frontmatter=args.include_frontmatter,
        include_backmatter=args.include_backmatter,
        include_appendices=not args.no_appendices,
        regex_filter=args.regex,
        overlap=getattr(args, "overlap", False),
        use_toc=not args.no_toc,
        ocr=args.ocr,
        ocr_scan_all=args.ocr_scan_all,
        toc_scan_pages=args.toc_scan_pages,
        page_offset=args.page_offset,
        compress_images=getattr(args, "compress_images", False),
        image_quality=getattr(args, "image_quality", 82),
        image_max_dim=getattr(args, "image_max_dim", 1600),
        filename_template=getattr(args, "template", "{index:02d}_{title}.pdf"),
        password=args.password,
    )


def _format_plan_table(plan: SplitPlan, file_size_mb: Optional[float] = None) -> str:
    lines: List[str] = []
    size_part = f" | Size: {file_size_mb:.2f} MB" if file_size_mb is not None else ""
    kind_label = "scanned" if plan.is_scanned else "digital"
    offset_part = f" | Offset: {plan.page_offset:+d}" if plan.page_offset is not None else ""
    lines.append(
        f"Source : {Path(plan.source_pdf).name} ({plan.total_pages} pages{size_part}, {kind_label})"
    )
    lines.append(
        f"Method : {plan.detection_method}{offset_part} | Sections: {len(plan.chapters)}"
    )
    lines.append("")
    lines.append(f"{'#':>3}  {'Kind':<11}  {'Start':>5}  {'End':>5}  {'Pages':>5}  Title")
    lines.append("-" * 80)
    for ch in plan.chapters:
        lines.append(
            f"{ch.index:>3}  {ch.kind.value:<11}  {ch.start_page + 1:>5}  "
            f"{ch.end_page + 1:>5}  {ch.page_count:>5}  {ch.title}"
        )
    if plan.warnings:
        lines.append("")
        for w in plan.warnings:
            lines.append(f"WARNING: {w}")
    return "\n".join(lines)


def _build_plan_for_pdf(pdf_path: Path, args: argparse.Namespace, options: SplitOptions) -> SplitPlan:
    if getattr(args, "from_plan", None):
        plan = SplitPlan.from_json(Path(args.from_plan))
        if not plan.source_pdf:
            plan.source_pdf = str(pdf_path)
        return plan

    doc = open_pdf(pdf_path, password=options.password)
    try:
        scanned = is_scanned_pdf(doc)
        if getattr(args, "pages", None):
            chapters = parse_manual_pages(args.pages, doc.page_count)
            return SplitPlan(
                source_pdf=str(pdf_path),
                total_pages=doc.page_count,
                is_scanned=scanned,
                detection_method="manual_pages",
                chapters=chapters,
            )

        if getattr(args, "chapters_file", None):
            offset = options.page_offset or 0
            chapters = parse_chapters_file(Path(args.chapters_file), doc.page_count, offset)
            return SplitPlan(
                source_pdf=str(pdf_path),
                total_pages=doc.page_count,
                is_scanned=scanned,
                detection_method="chapters_file",
                page_offset=offset if options.page_offset is not None else None,
                chapters=chapters,
            )

        return detect_chapters(doc, str(pdf_path), options)
    finally:
        doc.close()


def _cmd_inspect(args: argparse.Namespace) -> int:
    pdf_path = Path(args.pdf)
    options = _options_from_args(args)
    plan = _build_plan_for_pdf(pdf_path, args, options)
    size_mb = pdf_path.stat().st_size / (1024 * 1024)
    print(_format_plan_table(plan, file_size_mb=size_mb))

    if args.export_plan:
        export_path = Path(args.export_plan)
        plan.to_json(export_path)
        print(f"\nExported plan to: {export_path}")
    return 0


def _cmd_split(args: argparse.Namespace) -> int:
    input_path = Path(args.input_path)
    if not input_path.exists():
        raise FileNotFoundError(f"Input path not found: {input_path}")

    options = _options_from_args(args)

    if input_path.is_dir():
        if args.from_plan or args.chapters_file or args.pages:
            raise ValueError("--from-plan, --chapters-file, and --pages require a single PDF input")
        pdf_files = sorted(input_path.glob("*.pdf"))
        if not pdf_files:
            print(f"No .pdf files found in directory: {input_path}")
            return 1
        base_out = Path(args.output) if args.output else Path("output")
        targets = [(pdf, base_out / sanitize_filename(pdf.stem, max_len=80)) for pdf in pdf_files]
    else:
        default_out = Path("output") / sanitize_filename(input_path.stem, max_len=80)
        out_dir = Path(args.output) if args.output else default_out
        targets = [(input_path, out_dir)]

    for idx, (pdf_path, out_dir) in enumerate(targets, start=1):
        if len(targets) > 1:
            print(f"\n=== [{idx}/{len(targets)}] {pdf_path.name} ===")

        plan = _build_plan_for_pdf(pdf_path, args, options)
        size_mb = pdf_path.stat().st_size / (1024 * 1024)
        print(_format_plan_table(plan, file_size_mb=size_mb))

        if args.export_plan and len(targets) == 1:
            export_path = Path(args.export_plan)
            plan.to_json(export_path)
            print(f"\nExported plan to: {export_path}")

        if args.dry_run:
            print("\n[dry-run] No files written.")
            continue

        result = split_pdf(pdf_path, out_dir, plan, options)
        total_out_mb = result.total_output_bytes / (1024 * 1024)
        print(
            f"\nWritten {len(result.output_files)} file(s) ({total_out_mb:.2f} MB) -> {out_dir}"
        )

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="splitbook",
        description="Split PDF books (digital or scanned) into individual chapter PDFs.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser("inspect", help="Preview detected chapters without writing PDFs")
    p_inspect.add_argument("pdf", help="Path to PDF file")
    _add_detection_args(p_inspect)
    p_inspect.add_argument("--export-plan", default=None, help="Save detected plan to JSON")
    p_inspect.set_defaults(func=_cmd_inspect)

    p_split = sub.add_parser("split", help="Split a PDF file or a folder of PDFs into chapters")
    p_split.add_argument("input_path", help="Path to a PDF file or a directory containing PDFs")
    p_split.add_argument("-o", "--output", default=None, help="Output directory")
    _add_detection_args(p_split)
    p_split.add_argument("--dry-run", action="store_true", help="Preview plan without writing files")
    p_split.add_argument("--export-plan", default=None, help="Save detected plan to JSON")
    p_split.add_argument("--from-plan", default=None, help="Split using an edited JSON plan")
    p_split.add_argument(
        "--chapters-file",
        default=None,
        help="Manual chapter list ('start[-end] | Title' per line)",
    )
    p_split.add_argument(
        "--pages",
        default=None,
        help="Manual 1-based inclusive page ranges (e.g. '1-20,21-50')",
    )
    p_split.add_argument(
        "--overlap",
        action="store_true",
        help="Include boundary start page of next section when chapters share a page",
    )
    p_split.add_argument(
        "--compress-images",
        action="store_true",
        help="Recompress oversized images (>=500KB) to JPEG to prevent chapter bloat",
    )
    p_split.add_argument("--image-quality", type=int, default=82, help="JPEG quality (default: 82)")
    p_split.add_argument(
        "--image-max-dim",
        type=int,
        default=1600,
        help="Max image width/height in px when --compress-images is enabled (default: 1600)",
    )
    p_split.add_argument(
        "--template",
        default="{index:02d}_{title}.pdf",
        help="Output filename template (default: '{index:02d}_{title}.pdf')",
    )
    p_split.set_defaults(func=_cmd_split)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    _configure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
