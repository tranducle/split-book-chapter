"""Data models for splitbook."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


class SectionKind(str, Enum):
    """Logical section classification for detected PDF boundaries."""

    CHAPTER = "chapter"
    APPENDIX = "appendix"
    PART = "part"
    FRONTMATTER = "frontmatter"
    BACKMATTER = "backmatter"
    OTHER = "other"


@dataclass
class Chapter:
    """Represents a single output section with 0-based inclusive page bounds."""

    index: int
    title: str
    start_page: int
    end_page: int
    kind: SectionKind = SectionKind.CHAPTER
    level: int = 1
    chapter_number: Optional[str] = None
    confidence: float = 1.0
    source: str = "toc"

    @property
    def page_count(self) -> int:
        return max(0, self.end_page - self.start_page + 1)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "title": self.title,
            "start_page_1based": self.start_page + 1,
            "end_page_1based": self.end_page + 1,
            "page_count": self.page_count,
            "kind": self.kind.value,
            "level": self.level,
            "chapter_number": self.chapter_number,
            "confidence": round(self.confidence, 3),
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Chapter":
        if "start_page_1based" in data:
            start_page = int(data["start_page_1based"]) - 1
            end_page = int(data["end_page_1based"]) - 1
        else:
            start_page = int(data["start_page"])
            end_page = int(data["end_page"])

        return cls(
            index=int(data["index"]),
            title=str(data["title"]),
            start_page=start_page,
            end_page=end_page,
            kind=SectionKind(data.get("kind", SectionKind.CHAPTER.value)),
            level=int(data.get("level", 1)),
            chapter_number=data.get("chapter_number"),
            confidence=float(data.get("confidence", 1.0)),
            source=str(data.get("source", "manual")),
        )


@dataclass
class SplitPlan:
    """Complete plan of chapters to split from a source PDF."""

    source_pdf: str
    total_pages: int
    is_scanned: bool
    detection_method: str
    chapters: List[Chapter] = field(default_factory=list)
    page_offset: Optional[int] = None
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_pdf": self.source_pdf,
            "total_pages": self.total_pages,
            "is_scanned": self.is_scanned,
            "detection_method": self.detection_method,
            "page_offset": self.page_offset,
            "warnings": self.warnings,
            "chapters": [ch.to_dict() for ch in self.chapters],
        }

    def to_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    @classmethod
    def from_json(cls, path: Path) -> "SplitPlan":
        data = json.loads(path.read_text(encoding="utf-8"))
        chapters = [Chapter.from_dict(item) for item in data.get("chapters", [])]
        return cls(
            source_pdf=str(data.get("source_pdf", "")),
            total_pages=int(data.get("total_pages", 0)),
            is_scanned=bool(data.get("is_scanned", False)),
            detection_method=str(data.get("detection_method", "plan")),
            chapters=chapters,
            page_offset=data.get("page_offset"),
            warnings=list(data.get("warnings", [])),
        )


@dataclass
class SplitOptions:
    """Configuration options controlling detection, OCR, and splitting."""

    mode: str = "chapters"  # "chapters" or "all"
    level: Optional[int] = None
    include_frontmatter: bool = False
    include_backmatter: bool = False
    include_appendices: bool = True
    regex_filter: Optional[str] = None
    overlap: bool = False
    use_toc: bool = True
    ocr: str = "auto"  # "auto", "always", "off"
    ocr_scan_all: bool = False
    toc_scan_pages: int = 25
    page_offset: Optional[int] = None
    compress_images: bool = False
    image_quality: int = 82
    image_max_dim: int = 1600
    min_image_bytes: int = 500_000
    filename_template: str = "{index:02d}_{title}.pdf"
    password: Optional[str] = None


@dataclass
class SplitResult:
    """Outcome of executing a SplitPlan onto disk."""

    source_pdf: str
    output_dir: str
    plan: SplitPlan
    output_files: List[Path] = field(default_factory=list)
    total_output_bytes: int = 0

    def summary_dict(self) -> Dict[str, Any]:
        return {
            "source_pdf": self.source_pdf,
            "output_dir": self.output_dir,
            "chapters_written": len(self.output_files),
            "total_output_mb": round(self.total_output_bytes / (1024 * 1024), 2),
            "plan": asdict(self.plan),
        }
