"""Lean, accurate PDF book chapter splitter."""

__version__ = "2.0.0"

from .models import Chapter, SectionKind, SplitOptions, SplitPlan, SplitResult
from .detector import detect_chapters, is_scanned_pdf
from .splitter import (
    compress_large_images,
    parse_chapters_file,
    parse_manual_pages,
    split_pdf,
)

__all__ = [
    "__version__",
    "Chapter",
    "SectionKind",
    "SplitOptions",
    "SplitPlan",
    "SplitResult",
    "compress_large_images",
    "detect_chapters",
    "is_scanned_pdf",
    "parse_chapters_file",
    "parse_manual_pages",
    "split_pdf",
]
