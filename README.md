# eBook Image Extractor

Extract images from `EPUB`, `MOBI`, `AZW`, and `AZW3` files with reading-order support, image filtering, manifest output, and comic archive or PDF export.

## Highlights

- Reading-order-aware extraction for EPUB (OPF spine, HTML `<img>`, and SVG `<image>`) and MOBI/AZW
- Cover detection via EPUB 2/3 OPF metadata and MOBI EXTH `cover_offset`
- Image role classification (`cover`, `page`, `thumbnail`, `decoration`)
- Filtering by byte size, minimum width/height, and symmetric aspect ratio
- Thread-safe incremental deduplication with atomic persistent hash cache
- Optional `manifest.json` and `debug_order.json` output
- Export formats: `CBZ`, `CBR`, and `PDF` (PDF requires Pillow)
- Parallel extraction by file with collision-safe recursive output directories
- Subcommand-based CLI: `scan`, `extract`, `inspect`, `verify` (with legacy positional fallback)
- Optional JSON log formatting

## Installation

```bash
pip install -r requirements.txt
pip install -e .
```

## CLI

### Version

```bash
ebook-extract --version
```

### Scan

```bash
ebook-extract scan /path/to/books -r --format auto
```

### Extract

```bash
ebook-extract extract /path/to/books \
  --output-dir /path/to/exports \
  --format auto \
  --recursive \
  --manifest \
  --debug-order \
  --archive-format cbz \
  --hash-cache .cache/image_hashes.json \
  --parallelism 4
```

### Inspect

```bash
ebook-extract inspect /path/to/book.mobi --debug-order --verbose
```

### Verify

```bash
ebook-extract verify /path/to/books -r --format auto
```

## Common Extraction Flags

- `--output-dir, -o <path>` (`extract` only)
- `--format epub|mobi|auto`
- `--recursive, -r`
- `--min-size <bytes>`
- `--min-width <px>`
- `--min-height <px>`
- `--max-aspect-ratio <float>`
- `--no-dedup`
- `--add-ignore-hash <sha256>` (repeatable)
- `--all-images` (EPUB only)
- `--show-metadata`
- `--manifest`
- `--debug-order`
- `--archive-format cbz|cbr|pdf`
- `--hash-cache <path>`
- `--parallelism <n>`
- `--json-logs`
- `--dry-run`
- `--verbose, -v`

## Programmatic Usage

```python
from src import EPUBImageExtractor, MobiImageExtractor

epub = EPUBImageExtractor(
    min_image_size=2048,
    min_width=300,
    min_height=300,
    max_aspect_ratio=3.5,
    write_manifest=True,
    write_debug_order=True,
    archive_format="cbz",
    hash_cache_path=".cache/hashes.json",
    parallelism=2,
)

epub.extract_from_directory("books", recursive=True, output_base_dir="exports")

mobi = MobiImageExtractor(write_manifest=True, archive_format="cbr")
mobi.extract_from_directory("books", recursive=True, output_base_dir="exports")
```

## Output

For each book, the extractor creates a folder named after the ebook with files named like:

```text
0000_cover.jpg
0001_page.jpg
0002_page.jpg
```

When enabled:

- `manifest.json` is written to the output folder when `--manifest` is set
- `debug_order` is embedded inside `manifest.json` when both `--manifest` and `--debug-order` are set, or written to `debug_order.json` when only `--debug-order` is set
- Comic archives (`.cbz`, `.cbr`) or `.pdf` files are generated next to the output folder and include only extracted image files

## Notes

- DRM-protected or encrypted files are not supported and will fail with a clear error.
- `PDF` export requires Pillow:

```bash
pip install Pillow
```

## License

See [LICENSE](LICENSE) for license terms.
