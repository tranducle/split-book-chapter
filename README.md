<div align="center">

# Split Book Chapter (`splitbook`)

**A fast, lean CLI and Python library for splitting digital and scanned PDF books into individual chapter PDFs.**

[![CI](https://github.com/tranducle/split-book-chapter/actions/workflows/ci.yml/badge.svg)](https://github.com/tranducle/split-book-chapter/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Engine: PyMuPDF](https://img.shields.io/badge/engine-PyMuPDF-orange.svg)](https://pymupdf.readthedocs.io/)

</div>

---

## Features

- **Smart Table of Contents (TOC) Detection**
  - Automatically detects whether chapters live at Level 1 (`Chapter 1..N`) or Level 2 nested under Parts (`Part I -> Chapter 1..N`).
  - Fixes out-of-order bookmarks (e.g., frontmatter/online-elements entries placed at the end of the outline) and filters out `Glossary` / `Index` `A–Z` sub-entries.
  - Supports `--mode chapters` (default: main chapters + appendices) or `--mode all` (include cover, frontmatter, parts, glossary, index).
- **Font & Layout Fallback**
  - For digital PDFs without embedded bookmarks, inspects font sizes, bold weights, and top-of-page positioning via PyMuPDF `page.get_text("dict")` (no heavy external parsers needed).
- **Scanned Book Support (`RapidOCR`)**
  - Automatically distinguishes image-only scanned PDFs from digital PDFs.
  - **Tier 1 (Printed TOC + Auto Offset)**: OCRs initial pages to parse the printed Table of Contents and automatically calibrates `offset = PDF_page - printed_book_page` by cross-checking chapter headings.
  - **Tier 2 (Top-Header Scan)**: When no printed TOC is present, scans only the top 30% of pages to locate chapter headings cleanly and quickly.
  - Works out of the box on Windows, macOS, and Linux via ONNX Runtime — **no external Tesseract binary required**.
- **Lossless Slicing & Optional Bloat Reduction**
  - Uses PyMuPDF `insert_pdf` for fast, lossless chapter extraction with metadata preservation.
  - Optional `--compress-images` flag recompresses oversized opaque XObject images (e.g., 15–20 MB shared chapter-opener backgrounds used by some technical publishers) to crisp RGB JPEG.
- **Inspect, Edit, Batch & Manual Modes**
  - Preview chapter boundaries with `inspect` or `--dry-run`.
  - Export an editable JSON plan (`--export-plan`), tweak titles or page bounds, and split with `--from-plan`.
  - Manual splitting via `--chapters-file` (with `--page-offset`) or `--pages "1-20,21-50"`.
  - Split a single book or batch-process an entire folder of PDFs.
- **Cross-Platform Safe Filenames**
  - Sanitizes Unicode titles (English & Vietnamese headings supported), strips invalid characters, and guards against Windows reserved filenames and path traversal.

---

## Installation

```bash
git clone https://github.com/tranducle/split-book-chapter.git
cd split-book-chapter

# Core installation (digital PDFs with TOC or font-layout detection)
pip install -e .

# Optional: add scanned PDF OCR support (RapidOCR, no Tesseract needed)
pip install -e ".[ocr]"

# Optional: add oversized image recompression (--compress-images)
pip install -e ".[compress]"

# Everything (OCR + image compression)
pip install -e ".[all]"
```

---

## Quick Start

### 1. Preview chapters without writing files
```bash
splitbook inspect path/to/book.pdf
# or: python -m splitbook inspect path/to/book.pdf
```

Example output:
```text
Source : book.pdf (392 pages | Size: 6.44 MB, digital)
Method : toc_L2 | Sections: 10

  #  Kind         Start    End  Pages  Title
--------------------------------------------------------------------------------
  1  chapter         35     60     26  Chapter 1: What Is AI?
  2  chapter         61    106     46  Chapter 2: Working with Models
  ...
```

### 2. Split a single book
```bash
splitbook split path/to/book.pdf -o output/my_book
```

### 3. Batch split an entire folder of books
```bash
splitbook split path/to/books_folder -o output
```

### 4. Reduce output size for image-heavy publisher PDFs
Some technical publishers embed a large CMYK background image (~15–20 MB) on every chapter opener, causing every extracted chapter file to duplicate that image. Enable `--compress-images` to downscale/recompress oversized images (>500 KB):
```bash
splitbook split path/to/book.pdf -o output/my_book --compress-images
```

### 5. Export, review/edit, and split from a JSON plan
```bash
splitbook inspect path/to/book.pdf --export-plan plan.json
# Edit plan.json if you want to adjust chapter titles or page ranges
splitbook split path/to/book.pdf --from-plan plan.json -o output/my_book
```

---

## CLI Options Reference

| Flag | Default | Description |
|---|---|---|
| `--mode {chapters,all}` | `chapters` | Export chapters (+ optional appendices) or all structural TOC sections |
| `--level N` | auto | Force a specific TOC bookmark depth (`1`, `2`, `3`, ...) |
| `--include-frontmatter` | off | Include Cover, Title, Preface, Introduction in `chapters` mode |
| `--include-backmatter` | off | Include Glossary, Index, Bibliography in `chapters` mode |
| `--no-appendices` | off | Exclude Appendices in `chapters` mode |
| `--regex PATTERN` | none | Case-insensitive regex filter on section titles |
| `--overlap` | off | Include the first page of the next section at the end of each chapter |
| `--no-toc` | off | Ignore embedded bookmarks and use font/layout or OCR detection |
| `--dry-run` | off | Preview split plan without writing PDFs |
| `--pages SPEC` | none | Manual 1-based inclusive page ranges (e.g. `"1-20,21-50,51-80"`) |
| `--chapters-file PATH` | none | Manual chapter list file (`start[-end] \| Title` per line) |
| `--page-offset N` | auto | Manual `PDF_page - Book_printed_page` offset |
| `--compress-images` | off | Recompress oversized opaque images (`>=500 KB`) to JPEG |
| `--image-quality N` | `82` | JPEG quality when `--compress-images` is enabled |
| `--image-max-dim N` | `1600` | Max width/height in pixels when `--compress-images` is enabled |
| `--template STR` | `{index:02d}_{title}.pdf` | Output filename template (`index`, `chapter_number`, `title`, `start_page`, `end_page`) |
| `--password STR` | none | Password for encrypted PDF files |

---

## Handling Scanned PDF Books

When `splitbook` detects an image-only PDF (`--ocr auto`, default):

1. **Embedded Outlines First**: If the scanned PDF already has bookmarks, `splitbook` splits directly without running OCR.
2. **Tier 1 — Printed TOC + Auto Offset Calibration**:
   - OCRs up to `--toc-scan-pages` (default `25`) initial pages using `RapidOCR`.
   - Automatically finds `page_offset = PDF_page - printed_page` by checking Chapter 1 & Chapter 2 headings.
   - Always preview with `--dry-run` first; if the scan is noisy, override with `--page-offset`:
     ```bash
     splitbook split scanned_book.pdf --dry-run --page-offset 14
     ```
3. **Tier 2 — Top-Header Scan (No Printed TOC)**:
   - Runs automatically on small scanned PDFs (`<= 60` pages). For larger scanned books without a TOC, opt in with `--ocr-scan-all` (crops only the top 30% of each page for speed):
     ```bash
     splitbook split scanned_no_toc.pdf --ocr-scan-all --dry-run
     ```
4. **Manual Chapter File (`--chapters-file`)**:
   For heavily skewed scans or multi-column TOCs, create a `chapters.txt` file using printed page numbers and supply `--page-offset`:
   ```text
   # printed_page | Title
   1 | Chapter 1: Introduction
   25 | Chapter 2: Core Architecture
   61-95 | Chapter 3: Security Controls
   ```
   ```bash
   splitbook split scanned_book.pdf --chapters-file chapters.txt --page-offset 14 -o output/scanned
   ```

> **Tip for ultra-messy scans:** You can preprocess a scanned PDF with [OCRmyPDF](https://github.com/ocrmypdf/OCRmyPDF) (`ocrmypdf --deskew --clean input.pdf searchable.pdf`) to embed a searchable text layer permanently, or extract complex layouts with [Docling](https://github.com/docling-project/docling), then slice with `splitbook`.

---

## Python API

```python
from pathlib import Path
from splitbook import SplitOptions, detect_chapters, split_pdf
from splitbook.splitter import open_pdf

pdf_path = Path("book.pdf")
options = SplitOptions(mode="chapters", compress_images=False)

with open_pdf(pdf_path) as doc:
    plan = detect_chapters(doc, str(pdf_path), options)

for ch in plan.chapters:
    print(f"{ch.index:02d}. {ch.title} (pp. {ch.start_page + 1}-{ch.end_page + 1})")

result = split_pdf(pdf_path, Path("output/book"), plan, options)
print(f"Wrote {len(result.output_files)} chapter files.")
```

---

## Project Structure

```text
split-book-chapter/
├── splitbook/
│   ├── __init__.py
│   ├── __main__.py
│   ├── cli.py          # CLI entrypoints (`inspect`, `split`)
│   ├── detector.py     # Smart TOC & PyMuPDF font-layout detection
│   ├── models.py       # Chapter, SplitPlan, SplitOptions, SplitResult
│   ├── ocr.py          # Two-tier RapidOCR scanned-book detector & offset calibration
│   ├── patterns.py     # Heading classification & Windows/POSIX filename sanitization
│   └── splitter.py     # PDF slicing, metadata preservation & image compression
├── tests/              # Self-contained pytest suite with synthetic digital & scanned PDFs
├── pyproject.toml
├── requirements.txt
├── LICENSE
└── README.md
```

---

## Running Tests

```bash
pip install -e ".[all,dev]"
pytest -v
```

---

## License

Released under the [MIT License](LICENSE).
