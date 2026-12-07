"""Regex patterns, section classification, and filename sanitization."""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

from .models import SectionKind

PART_RE = re.compile(
    r"^(?:Part|Phần)\s+(?:[IVXLCDM]+|\d+|One|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten)\b",
    re.IGNORECASE,
)

CHAPTER_RE = re.compile(
    r"^(?:Chapter|Chap\.?|Ch\.?|Chương|Bài|Module|Unit|Lesson|Lecture)\s+"
    r"(\d+|[IVXLCDM]+|One|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten|Eleven|Twelve)\b",
    re.IGNORECASE,
)

# Case-sensitive on the first title letter so prose like "12 things to know" is ignored.
NUMBERED_HEADING_RE = re.compile(
    r"^(\d{1,3})[.:)\s]+\s*([A-ZÀ-Ỹ][^\n]{2,})"
)

APPENDIX_RE = re.compile(
    r"^(?:Appendix|Phụ\s*lục)(?:\s+([A-Z0-9]+))?\b",
    re.IGNORECASE,
)

FRONTMATTER_RE = re.compile(
    r"^(?:"
    r"Cover|Title\s+Page|Copyright(?:\s+Page)?|Dedication|Acknowledgments?|"
    r"About\s+the\s+Authors?|About\s+the\s+Technical\s+Reviewers?|"
    r"Preface|Foreword|Contents\s+at\s+a\s+Glance|Table\s+of\s+Contents|Contents|"
    r"Introduction|Mục\s+lục|Lời\s+(?:nói\s+đầu|mở\s+đầu)|"
    r"Online\s+Elements|Reader\s+Services|We\s+Want\s+to\s+Hear|"
    r"Pearson.*Commitment|Companion\s+Website|Assessing\s+Exam\s+Readiness|"
    r"Premium\s+Edition"
    r")\b",
    re.IGNORECASE,
)

BACKMATTER_RE = re.compile(
    r"^(?:"
    r"Glossary|Index|Bibliography|References|Tài\s+liệu\s+tham\s+khảo|"
    r"Colophon|Afterword|Epilogue|Credits"
    r")\b",
    re.IGNORECASE,
)

TOC_PAGE_HEADER_RE = re.compile(
    r"^(?:Table\s+of\s+)?Contents$|^Contents\s+at\s+a\s+Glance$|^Mục\s+lục$",
    re.IGNORECASE,
)

# Matches TOC entries with dotted/dashed leaders or wide spacing ending in a page number.
TOC_LINE_RE = re.compile(
    r"^(.+?)\s*(?:(?:\s*\.){2,}|_{2,}|-{2,}|\s{2,})\s*(\d{1,4})\s*$"
)
TOC_LOOSE_CHAPTER_LINE_RE = re.compile(
    r"^((?:Chapter|Chap\.?|Ch\.?|Chương|Part|Phần|Appendix|Phụ\s*lục)\s+.+?)\s+(\d{1,4})\s*$",
    re.IGNORECASE,
)

WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def normalize_title(title: str) -> str:
    """Collapse internal whitespace and strip surrounding punctuation/spaces."""
    cleaned = " ".join(title.replace("\r", " ").replace("\n", " ").replace("\t", " ").split())
    return cleaned.strip()


def classify_title(title: str, parent_is_part: bool = False) -> SectionKind:
    """Classify a heading/bookmark title into a SectionKind."""
    norm = normalize_title(title)
    if not norm:
        return SectionKind.OTHER
    if CHAPTER_RE.match(norm):
        return SectionKind.CHAPTER
    if APPENDIX_RE.match(norm):
        return SectionKind.APPENDIX
    if PART_RE.match(norm):
        return SectionKind.PART
    if FRONTMATTER_RE.match(norm):
        return SectionKind.FRONTMATTER
    if BACKMATTER_RE.match(norm):
        return SectionKind.BACKMATTER
    if parent_is_part and NUMBERED_HEADING_RE.match(norm):
        return SectionKind.CHAPTER
    return SectionKind.OTHER


def extract_chapter_number(title: str) -> Optional[str]:
    """Extract chapter/appendix identifier from a heading title if present."""
    norm = normalize_title(title)
    for regex in (CHAPTER_RE, APPENDIX_RE, PART_RE):
        m = regex.match(norm)
        if m and m.lastindex:
            return m.group(1)
    m_num = NUMBERED_HEADING_RE.match(norm)
    if m_num:
        return m_num.group(1)
    return None


def sanitize_filename(name: str, max_len: int = 100) -> str:
    """Sanitize a string into a safe cross-platform/Windows filename component."""
    if not name:
        return "untitled"

    text = unicodedata.normalize("NFC", name)
    text = "".join(ch for ch in text if not unicodedata.category(ch).startswith("C"))
    text = text.replace("..", "_").replace("/", "_").replace("\\", "_")

    for ch in '<>:"|?*':
        text = text.replace(ch, "_")

    text = re.sub(r"\s+", " ", text).strip(" ._-")
    text = re.sub(r"_+", "_", text)

    if not text:
        text = "untitled"

    # Preserve .pdf extension if sanitizing a full filename.
    stem, ext = (text[:-4], ".pdf") if text.lower().endswith(".pdf") else (text, "")
    stem = stem.strip(" ._-") or "untitled"

    if stem.upper() in WINDOWS_RESERVED_NAMES:
        stem = f"_{stem}"

    allowed_stem_len = max(16, max_len - len(ext))
    if len(stem) > allowed_stem_len:
        stem = stem[:allowed_stem_len].rstrip(" ._-")

    return f"{stem}{ext}"
