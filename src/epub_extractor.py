"""EPUB Image Extractor.

Extracts images from EPUB files with proper reading order from the OPF spine.
"""

import argparse
import logging
import os
import posixpath
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import unquote, urlsplit
import zipfile

from bs4 import BeautifulSoup
from bs4.element import Tag

from .base_extractor import BaseExtractor, BookMetadata, ExtractionStats
from .exceptions import ExtractionError, InvalidFileError, OutputDirectoryError
from .image_analysis import classify_image, parse_image_metrics


class EPUBImageExtractor(BaseExtractor):
    """Extract images from EPUB files with filtering and organization capabilities."""

    SUPPORTED_EXTENSIONS: Set[str] = {".epub"}
    HTML_EXTENSIONS: Tuple[str, ...] = (".xhtml", ".html", ".htm")

    IMAGE_EXTENSIONS: Set[str] = {
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
        ".bmp",
        ".svg",
    }

    def __init__(
        self,
        ignored_hashes: Optional[Set[str]] = None,
        min_image_size: int = 0,
        min_width: int = 0,
        min_height: int = 0,
        max_aspect_ratio: float = 0.0,
        enable_deduplication: bool = True,
        logger: Optional[logging.Logger] = None,
        show_progress: bool = True,
        write_manifest: bool = False,
        write_debug_order: bool = False,
        archive_format: Optional[str] = None,
        hash_cache_path: Optional[str] = None,
        parallelism: int = 1,
    ):
        """Initialize the EPUB image extractor.

        :param ignored_hashes: Optional set of SHA256 hashes to ignore.
        :param min_image_size: Minimum image byte size to keep.
        :param min_width: Minimum image width in pixels to keep.
        :param min_height: Minimum image height in pixels to keep.
        :param max_aspect_ratio: Maximum allowed aspect ratio before filtering.
        :param enable_deduplication: Whether to deduplicate images within a book.
        :param logger: Optional custom logger instance.
        :param show_progress: Whether to show a progress bar when available.
        :param write_manifest: Whether to write ``manifest.json`` per book.
        :param write_debug_order: Whether to record image ordering debug metadata.
        :param archive_format: Optional archive export format (``cbz``, ``cbr``, ``pdf``).
        :param hash_cache_path: Optional JSON file path for incremental deduplication.
        :param parallelism: Number of worker threads for directory extraction.
        """
        super().__init__(
            ignored_hashes=ignored_hashes,
            min_image_size=min_image_size,
            min_width=min_width,
            min_height=min_height,
            max_aspect_ratio=max_aspect_ratio,
            enable_deduplication=enable_deduplication,
            logger=logger,
            show_progress=show_progress,
            write_manifest=write_manifest,
            write_debug_order=write_debug_order,
            archive_format=archive_format,
            hash_cache_path=hash_cache_path,
            parallelism=parallelism,
        )

    def _is_html_file(self, path: str) -> bool:
        """Check whether an archive member path is an HTML or XHTML document.

        :param path: Archive member path.
        :return: ``True`` when the path ends with a supported HTML extension.
        """
        return path.lower().endswith(self.HTML_EXTENSIONS)

    def _is_external_reference(self, ref: str) -> bool:
        """Check whether an image source reference points outside the EPUB archive.

        :param ref: Raw ``src`` or ``href`` attribute value.
        :return: ``True`` for external URLs or inline data URIs.
        """
        lowered = ref.strip().lower()
        return lowered.startswith(("http://", "https://", "data:", "mailto:", "//"))

    def find_files(self, directory: str, recursive: bool = False) -> List[str]:
        """Find EPUB files inside a directory.

        :param directory: Root directory to scan.
        :param recursive: Whether to scan subdirectories recursively.
        :return: Sorted list of EPUB file paths.
        """
        epub_files = []
        if recursive:
            for root, _, files in os.walk(directory):
                for file_name in files:
                    if file_name.lower().endswith(".epub"):
                        epub_files.append(os.path.join(root, file_name))
        else:
            for file_name in os.listdir(directory):
                if file_name.lower().endswith(".epub"):
                    epub_files.append(os.path.join(directory, file_name))
        return sorted(epub_files)

    def find_epub_files(self, directory: str) -> List[str]:
        """Find EPUB files directly inside a directory without recursion.

        :param directory: Directory to scan.
        :return: Sorted list of EPUB file paths.
        """
        return self.find_files(directory, recursive=False)

    def normalize_path(self, base_path: str, relative_path: str) -> str:
        """Resolve a relative URI reference against a base archive member path.

        :param base_path: Archive path of the referencing HTML or OPF file.
        :param relative_path: Raw relative path or URI reference.
        :return: Normalized POSIX archive member path.
        """
        clean_path = unquote(urlsplit(relative_path.strip()).path).replace("\\", "/")
        if clean_path.startswith("/"):
            return posixpath.normpath(clean_path.lstrip("/"))
        base_dir = posixpath.dirname(base_path.replace("\\", "/"))
        combined = posixpath.join(base_dir, clean_path) if base_dir else clean_path
        return posixpath.normpath(combined)

    def _find_opf_path(
        self, zipf: zipfile.ZipFile, all_files: List[str]
    ) -> Optional[str]:
        """Locate the OPF package document inside an EPUB archive.

        :param zipf: Open EPUB zip archive.
        :param all_files: List of all member names in the archive.
        :return: OPF archive path or ``None`` when unavailable.
        """
        try:
            with zipf.open("META-INF/container.xml") as handle:
                container_soup = BeautifulSoup(handle.read(), "xml")
                rootfile = container_soup.find("rootfile")
                if rootfile and isinstance(rootfile, Tag):
                    full_path = rootfile.get("full-path")
                    if full_path:
                        decoded = unquote(str(full_path)).replace("\\", "/")
                        if decoded in all_files:
                            return decoded
                        return str(full_path)
        except Exception:
            pass

        opf_files = [f for f in all_files if f.lower().endswith(".opf")]
        return opf_files[0] if opf_files else None

    def _find_cover_path(
        self, opf_soup: BeautifulSoup, opf_path: str, all_files: List[str]
    ) -> Optional[str]:
        """Detect the cover image archive path from OPF metadata and manifest.

        :param opf_soup: Parsed OPF XML document.
        :param opf_path: Archive path of the OPF file.
        :param all_files: List of all archive member names.
        :return: Resolved cover image archive path or ``None``.
        """
        manifest = opf_soup.find("manifest")
        if not manifest or not isinstance(manifest, Tag):
            return None

        id_to_href: Dict[str, str] = {}
        for item in manifest.find_all("item"):
            if not isinstance(item, Tag):
                continue
            item_id = item.get("id")
            href = item.get("href")
            if item_id and href:
                id_to_href[str(item_id)] = str(href)
            properties = str(item.get("properties", "")).split()
            if "cover-image" in properties and href:
                resolved = self.normalize_path(opf_path, str(href))
                if resolved in all_files:
                    return resolved

        for meta in opf_soup.find_all("meta"):
            if not isinstance(meta, Tag):
                continue
            if str(meta.get("name", "")).lower() == "cover":
                cover_id = meta.get("content")
                if cover_id and str(cover_id) in id_to_href:
                    resolved = self.normalize_path(opf_path, id_to_href[str(cover_id)])
                    if resolved in all_files:
                        return resolved

        return None

    def get_reading_order(
        self, zipf: zipfile.ZipFile, all_files: List[str]
    ) -> List[str]:
        """Determine HTML document reading order from the EPUB OPF spine.

        :param zipf: Open EPUB zip archive.
        :param all_files: List of all archive member names.
        :return: Ordered list of HTML/XHTML archive paths.
        """
        try:
            opf_path = self._find_opf_path(zipf, all_files)

            if opf_path:
                with zipf.open(opf_path) as handle:
                    opf_soup = BeautifulSoup(handle.read(), "xml")

                manifest = opf_soup.find("manifest")
                id_to_href: Dict[str, str] = {}
                if manifest and isinstance(manifest, Tag):
                    for item in manifest.find_all("item"):
                        if isinstance(item, Tag):
                            item_id = item.get("id")
                            item_href = item.get("href")
                            if item_id and item_href:
                                id_to_href[str(item_id)] = str(item_href)

                spine = opf_soup.find("spine")
                ordered_files: List[str] = []
                if spine and isinstance(spine, Tag):
                    for itemref in spine.find_all("itemref"):
                        if isinstance(itemref, Tag):
                            idref = itemref.get("idref")
                            if idref and str(idref) in id_to_href:
                                href = id_to_href[str(idref)]
                                full_path = self.normalize_path(opf_path, href)
                                if (
                                    full_path in all_files
                                    and self._is_html_file(full_path)
                                    and full_path not in ordered_files
                                ):
                                    ordered_files.append(full_path)

                html_files = sorted(f for f in all_files if self._is_html_file(f))
                for html_file in html_files:
                    if html_file not in ordered_files:
                        ordered_files.append(html_file)

                if ordered_files:
                    return ordered_files

        except Exception as exc:
            self.logger.warning(f"Could not read reading order from OPF: {exc}")

        html_files = [f for f in all_files if self._is_html_file(f)]
        return sorted(html_files)

    def _extract_raw_image_refs_from_html(self, content: bytes) -> List[str]:
        """Extract raw image source attributes from HTML and SVG elements in document order.

        :param content: Raw HTML or XHTML bytes.
        :return: Ordered list of raw image path strings.
        """
        soup = BeautifulSoup(content, "html.parser")
        refs: List[str] = []
        for tag in soup.find_all(["img", "image"]):
            if not isinstance(tag, Tag):
                continue
            raw_ref = None
            if tag.name == "img":
                raw_ref = tag.get("src")
            else:
                raw_ref = tag.get("xlink:href") or tag.get("href")
            if raw_ref and isinstance(raw_ref, str) and raw_ref.strip():
                refs.append(raw_ref)
        return refs

    def extract_image_references(
        self, zipf: zipfile.ZipFile, all_files: List[str]
    ) -> Tuple[List[str], List[str]]:
        """Collect resolved image paths referenced by HTML files in reading order.

        :param zipf: Open EPUB zip archive.
        :param all_files: List of all archive member names.
        :return: Tuple of ``(found_image_paths, missing_image_paths)``.
        """
        html_files = self.get_reading_order(zipf, all_files)
        image_paths: List[str] = []
        missing_images: List[str] = []
        all_files_set = set(all_files)

        for html_file in html_files:
            try:
                with zipf.open(html_file) as handle:
                    raw_refs = self._extract_raw_image_refs_from_html(handle.read())
                for raw_src in raw_refs:
                    if self._is_external_reference(raw_src):
                        continue
                    resolved = self.normalize_path(html_file, raw_src)
                    if resolved in all_files_set:
                        if resolved not in image_paths:
                            image_paths.append(resolved)
                    else:
                        missing_images.append(resolved)
            except Exception as exc:
                self.logger.warning(f"Error processing {html_file}: {exc}")

        return image_paths, missing_images

    def extract_metadata(self, file_path: str) -> BookMetadata:
        """Extract title, author, publisher, language, and cover image from an EPUB.

        :param file_path: Path to the EPUB file.
        :return: Populated :class:`BookMetadata` object.
        """
        metadata = BookMetadata()

        try:
            with zipfile.ZipFile(file_path, "r") as zipf:
                all_files = zipf.namelist()
                opf_path = self._find_opf_path(zipf, all_files)

                if opf_path:
                    with zipf.open(opf_path) as handle:
                        opf_soup = BeautifulSoup(handle.read(), "xml")

                    title_tag = opf_soup.find("dc:title")
                    if title_tag:
                        metadata.title = title_tag.get_text().strip()

                    creator_tag = opf_soup.find("dc:creator")
                    if creator_tag:
                        metadata.author = creator_tag.get_text().strip()

                    publisher_tag = opf_soup.find("dc:publisher")
                    if publisher_tag:
                        metadata.publisher = publisher_tag.get_text().strip()

                    language_tag = opf_soup.find("dc:language")
                    if language_tag:
                        metadata.language = language_tag.get_text().strip()

                    cover_path = self._find_cover_path(opf_soup, opf_path, all_files)
                    if cover_path:
                        try:
                            metadata.cover_image = zipf.read(cover_path)
                        except Exception:
                            pass

        except Exception as exc:
            self.logger.warning(f"Could not extract metadata from {file_path}: {exc}")

        return metadata

    def _detect_cover_path(
        self, zipf: zipfile.ZipFile, all_files: List[str]
    ) -> Optional[str]:
        """Resolve the OPF-declared cover image path for an open EPUB archive.

        :param zipf: Open EPUB zip archive.
        :param all_files: List of all archive member names.
        :return: Archive path of the cover image or ``None``.
        """
        try:
            opf_path = self._find_opf_path(zipf, all_files)
            if not opf_path:
                return None
            with zipf.open(opf_path) as handle:
                opf_soup = BeautifulSoup(handle.read(), "xml")
            return self._find_cover_path(opf_soup, opf_path, all_files)
        except Exception:
            return None

    def extract_images(
        self,
        file_path: str,
        output_dir: str,
        dry_run: bool = False,
        use_html_refs: bool = True,
    ) -> ExtractionStats:
        """Extract images from a single EPUB file.

        :param file_path: Source EPUB file path.
        :param output_dir: Destination directory for extracted images.
        :param dry_run: When ``True``, simulate extraction without writing files.
        :param use_html_refs: When ``True``, extract images in HTML/spine reading order.
        :return: Extraction statistics for the processed EPUB.
        :raises InvalidFileError: When the file is not a valid ZIP/EPUB archive.
        :raises OutputDirectoryError: When creating or cleaning ``output_dir`` fails.
        :raises ExtractionError: When an unexpected extraction failure occurs.
        """
        stats = ExtractionStats()
        manifest = None
        debug_order = {
            "mode": "epub",
            "use_html_refs": use_html_refs,
            "ordered_html_files": [],
            "image_references": [],
            "saved_mappings": [],
        }

        try:
            with zipfile.ZipFile(file_path, "r") as zipf:
                all_files = zipf.namelist()
                cover_path = self._detect_cover_path(zipf, all_files)
                if not dry_run and (
                    self.write_manifest or self.write_debug_order or self.archive_format
                ):
                    manifest = self.build_manifest(file_path, output_dir)

                if use_html_refs:
                    debug_order["ordered_html_files"] = self.get_reading_order(
                        zipf, all_files
                    )
                    image_paths, missing_images = self.extract_image_references(
                        zipf, all_files
                    )
                    debug_order["image_references"] = image_paths.copy()
                    if not image_paths:
                        image_paths = sorted(
                            f
                            for f in all_files
                            if os.path.splitext(f)[1].lower() in self.IMAGE_EXTENSIONS
                        )
                        self.logger.info(
                            f"No valid HTML images found. Using {len(image_paths)} images from ZIP."
                        )
                    else:
                        self.logger.info(f"{len(image_paths)} image(s) found via HTML.")
                else:
                    image_paths = sorted(
                        f
                        for f in all_files
                        if os.path.splitext(f)[1].lower() in self.IMAGE_EXTENSIONS
                    )
                    missing_images = []
                    debug_order["image_references"] = image_paths.copy()
                    self.logger.info(
                        f"Extracting all {len(image_paths)} images found in ZIP."
                    )

                if dry_run:
                    for img_path in image_paths:
                        try:
                            img_data = zipf.read(img_path)
                            metrics = parse_image_metrics(img_data)
                            img_hash = self.hash_bytes_sha256(img_data)
                            should_skip, reason = self.should_skip_image(
                                img_data, img_hash, metrics
                            )
                            if not should_skip:
                                self.record_extracted_hash(img_hash, update_cache=False)
                                stats.saved += 1
                            else:
                                self.record_skip_reason(stats, reason)
                        except Exception:
                            missing_images.append(img_path)
                    stats.missing = len(set(missing_images))
                    self.set_last_debug_order(debug_order)
                    return stats

                self.prepare_output_directory(output_dir)

                for img_path in image_paths:
                    try:
                        img_data = zipf.read(img_path)
                        metrics = parse_image_metrics(img_data)
                        img_hash = self.hash_bytes_sha256(img_data)
                        should_skip, reason = self.should_skip_image(
                            img_data, img_hash, metrics
                        )

                        if should_skip:
                            self.record_skip_reason(stats, reason)
                            continue

                        ext = os.path.splitext(img_path)[1].lower() or metrics.extension
                        is_cover = (
                            cover_path is not None and img_path == cover_path
                        ) or ("cover" in os.path.basename(img_path).lower())
                        classification = classify_image(metrics, is_cover=is_cover)
                        output_path = self.save_image(
                            img_data,
                            output_dir,
                            stats.saved,
                            ext,
                            classification=classification,
                            img_hash=img_hash,
                        )
                        if manifest:
                            self.add_manifest_item(
                                manifest=manifest,
                                index=stats.saved,
                                filename=os.path.basename(output_path),
                                source_ref=img_path,
                                image_hash=img_hash,
                                metrics=metrics,
                                classification=classification,
                            )
                        debug_order["saved_mappings"].append(
                            {
                                "source_ref": img_path,
                                "output_index": stats.saved,
                                "output_file": os.path.basename(output_path),
                            }
                        )
                        stats.saved += 1

                    except Exception:
                        missing_images.append(img_path)

                stats.missing = len(set(missing_images))
                self.finalize_book_output(output_dir, manifest, debug_order)

        except zipfile.BadZipFile as exc:
            raise InvalidFileError(
                file_path, "EPUB", "Invalid or corrupted ZIP file"
            ) from exc
        except (InvalidFileError, OutputDirectoryError):
            raise
        except Exception as exc:
            raise ExtractionError(file_path, str(exc)) from exc

        return stats

    def extract_images_from_epub(
        self, epub_path: str, output_dir: str, use_html_refs: bool = True
    ) -> Dict[str, int]:
        """Extract images from a single EPUB and return statistics as a dictionary.

        :param epub_path: Source EPUB file path.
        :param output_dir: Destination directory for extracted images.
        :param use_html_refs: When ``True``, extract images in HTML reading order.
        :return: Statistics dictionary.
        """
        self.reset_extraction_state()
        stats = self.extract_images(
            epub_path, output_dir, dry_run=False, use_html_refs=use_html_refs
        )
        return stats.to_dict()

    def extract_from_directory(
        self,
        directory: str,
        use_html_refs: bool = True,
        recursive: bool = False,
        dry_run: bool = False,
        output_base_dir: Optional[str] = None,
    ) -> Dict[str, ExtractionStats]:
        """Extract images from all EPUB files in a directory.

        :param directory: Directory containing EPUB files.
        :param use_html_refs: When ``True``, follow HTML reading order.
        :param recursive: Whether to search subdirectories recursively.
        :param dry_run: When ``True``, simulate extraction without writing files.
        :param output_base_dir: Optional base directory for extracted output folders.
        :return: Mapping of EPUB file paths to their extraction statistics.
        """
        return super().extract_from_directory(
            directory,
            recursive=recursive,
            dry_run=dry_run,
            output_base_dir=output_base_dir,
            use_html_refs=use_html_refs,
        )


def main() -> None:
    """Standalone CLI entry point for extracting images from EPUB files."""
    parser = argparse.ArgumentParser(description="Extract images from EPUB files")
    parser.add_argument(
        "directory",
        nargs="?",
        default=".",
        help="Directory containing EPUB files (default: current directory)",
    )
    parser.add_argument(
        "--all-images",
        action="store_true",
        help="Extract all images, not just those referenced in HTML",
    )
    parser.add_argument(
        "--add-ignore-hash", help="Add a SHA256 hash to the ignore list"
    )
    parser.add_argument(
        "--recursive",
        "-r",
        action="store_true",
        help="Search for EPUB files recursively",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be extracted without extracting",
    )
    parser.add_argument(
        "--min-size",
        type=int,
        default=0,
        help="Minimum image size in bytes to extract",
    )

    args = parser.parse_args()

    extractor = EPUBImageExtractor(min_image_size=args.min_size)

    if args.add_ignore_hash:
        extractor.add_ignored_hash(args.add_ignore_hash)
        print(f"Hash added to ignore list: {args.add_ignore_hash}")

    extractor.extract_from_directory(
        args.directory,
        use_html_refs=not args.all_images,
        recursive=args.recursive,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
