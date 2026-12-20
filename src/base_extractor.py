"""Base extractor class with common functionality for all ebook formats."""

from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import hashlib
import logging
import os
import shutil
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from tqdm import tqdm

    TQDM_AVAILABLE = True
except ImportError:
    TQDM_AVAILABLE = False

from .archive_exporter import export_directory_as_comic_archive
from .exceptions import OutputDirectoryError
from .hash_cache import HashCache
from .image_analysis import ImageMetrics, parse_image_metrics
from .manifest import (
    ExtractionManifest,
    ImageManifestItem,
    save_debug_order,
    save_manifest,
)
from .pdf_exporter import export_directory_as_pdf


@dataclass
class ExtractionStats:
    """Statistics for image extraction."""

    saved: int = 0
    ignored: int = 0
    missing: int = 0
    duplicates: int = 0
    filtered_by_size: int = 0
    filtered_by_dimensions: int = 0
    filtered_by_aspect_ratio: int = 0

    def to_dict(self) -> Dict[str, int]:
        """Convert extraction statistics to a plain dictionary.

        :return: Dictionary mapping statistic names to integer counts.
        """
        return {
            "saved": self.saved,
            "ignored": self.ignored,
            "missing": self.missing,
            "duplicates": self.duplicates,
            "filtered_by_size": self.filtered_by_size,
            "filtered_by_dimensions": self.filtered_by_dimensions,
            "filtered_by_aspect_ratio": self.filtered_by_aspect_ratio,
        }


@dataclass
class ImageInfo:
    """Information about an extracted image."""

    data: bytes
    extension: str
    original_path: str = ""
    hash: str = ""
    width: int = 0
    height: int = 0


@dataclass
class BookMetadata:
    """Metadata extracted from an ebook."""

    title: str = ""
    author: str = ""
    publisher: str = ""
    language: str = ""
    cover_image: Optional[bytes] = None


class BaseExtractor(ABC):
    """Abstract base class for ebook image extractors."""

    IMAGE_EXTENSIONS: Set[str] = {
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
        ".bmp",
    }

    DEFAULT_IGNORED_HASHES: Set[str] = {
        "1fcf4c601de84ae1d66e36f93b83b33b453f77aeb345be830f1fc66439fdb50d",
        "933f630f9a34dd68d5047813ec3272b8b3634011e5ed90be50dfd765a1303263",
        "ff1e53b8a020868ad267555daf1091ddafdb103a6364a87275bbf34a78ba7c84",
    }

    DEFAULT_MIN_IMAGE_SIZE: int = 1024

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
        """Initialize the base extractor configuration.

        :param ignored_hashes: Optional set of SHA256 hashes to ignore.
        :param min_image_size: Minimum image byte size to keep.
        :param min_width: Minimum image width in pixels to keep.
        :param min_height: Minimum image height in pixels to keep.
        :param max_aspect_ratio: Maximum allowed aspect ratio before filtering.
        :param enable_deduplication: Whether to deduplicate images within a book.
        :param logger: Optional custom logger instance.
        :param show_progress: Whether to show a tqdm progress bar when available.
        :param write_manifest: Whether to write ``manifest.json`` per book.
        :param write_debug_order: Whether to record image ordering debug metadata.
        :param archive_format: Optional archive export format (``cbz``, ``cbr``, ``pdf``).
        :param hash_cache_path: Optional JSON file path for incremental deduplication.
        :param parallelism: Number of worker threads for directory extraction.
        """
        self.ignored_hashes = (
            set(ignored_hashes)
            if ignored_hashes is not None
            else self.DEFAULT_IGNORED_HASHES.copy()
        )
        self.min_image_size = min_image_size
        self.min_width = min_width
        self.min_height = min_height
        self.max_aspect_ratio = max_aspect_ratio
        self.enable_deduplication = enable_deduplication
        self._thread_state = threading.local()
        self.logger = logger or self._setup_logger()
        self.show_progress = show_progress and TQDM_AVAILABLE
        self.write_manifest = write_manifest
        self.write_debug_order = write_debug_order
        self.archive_format = archive_format.lower() if archive_format else None
        self.parallelism = max(1, int(parallelism))
        self.hash_cache = HashCache(hash_cache_path) if hash_cache_path else None
        if self.hash_cache:
            self.hash_cache.load()

    def _setup_logger(self) -> logging.Logger:
        """Create and configure a default stream logger.

        :return: Configured logger instance.
        """
        logger = logging.getLogger(self.__class__.__name__)
        if not logger.handlers:
            handler = logging.StreamHandler()
            formatter = logging.Formatter(
                "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
                datefmt="%H:%M:%S",
            )
            handler.setFormatter(formatter)
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
        return logger

    def set_log_level(self, level: int) -> None:
        """Set the logger verbosity level.

        :param level: Standard ``logging`` level integer.
        """
        self.logger.setLevel(level)

    def hash_bytes_sha256(self, data: bytes) -> str:
        """Compute the lowercase hexadecimal SHA256 digest for binary data.

        :param data: Raw bytes to hash.
        :return: Hexadecimal SHA256 digest string.
        """
        return hashlib.sha256(data).hexdigest()

    def add_ignored_hash(self, hash_value: str) -> None:
        """Add a SHA256 hash to the ignore set.

        :param hash_value: Hexadecimal SHA256 hash string.
        """
        self.ignored_hashes.add(hash_value)
        self.logger.debug(f"Added hash to ignore list: {hash_value[:16]}...")

    def remove_ignored_hash(self, hash_value: str) -> None:
        """Remove a SHA256 hash from the ignore set if present.

        :param hash_value: Hexadecimal SHA256 hash string.
        """
        self.ignored_hashes.discard(hash_value)
        self.logger.debug(f"Removed hash from ignore list: {hash_value[:16]}...")

    def should_skip_image(
        self,
        data: bytes,
        img_hash: Optional[str] = None,
        metrics: Optional[ImageMetrics] = None,
    ) -> Tuple[bool, str]:
        """Determine whether an image should be filtered or skipped.

        :param data: Raw image bytes.
        :param img_hash: Optional precomputed SHA256 hash.
        :param metrics: Optional precomputed image metrics.
        :return: Tuple of ``(should_skip, reason)``.
        """
        if self.min_image_size > 0 and len(data) < self.min_image_size:
            return True, "too_small"

        if metrics is None:
            metrics = parse_image_metrics(data)

        if self.min_width > 0 and metrics.width > 0 and metrics.width < self.min_width:
            return True, "too_narrow"

        if self.min_height > 0 and metrics.height > 0 and metrics.height < self.min_height:
            return True, "too_short"

        if self.max_aspect_ratio > 0 and metrics.aspect_ratio > 0:
            ratio = metrics.aspect_ratio
            if ratio > self.max_aspect_ratio or (
                self.max_aspect_ratio > 1.0 and ratio < (1.0 / self.max_aspect_ratio)
            ):
                return True, "extreme_aspect_ratio"

        if img_hash is None:
            img_hash = self.hash_bytes_sha256(data)

        if self.hash_cache and self.hash_cache.contains(img_hash):
            return True, "duplicate_cache"

        if img_hash in self.ignored_hashes:
            return True, "ignored_hash"

        if self.enable_deduplication and img_hash in self._get_extracted_hashes():
            return True, "duplicate"

        return False, ""

    def record_skip_reason(self, stats: ExtractionStats, reason: str) -> None:
        """Increment the statistics counter corresponding to a skip reason.

        :param stats: Target extraction statistics instance.
        :param reason: Skip reason returned by :meth:`should_skip_image`.
        """
        if reason == "ignored_hash":
            stats.ignored += 1
        elif reason in {"duplicate", "duplicate_cache"}:
            stats.duplicates += 1
        elif reason == "too_small":
            stats.filtered_by_size += 1
        elif reason in {"too_narrow", "too_short"}:
            stats.filtered_by_dimensions += 1
        elif reason == "extreme_aspect_ratio":
            stats.filtered_by_aspect_ratio += 1

    def accumulate_stats(
        self, total: ExtractionStats, item: ExtractionStats
    ) -> None:
        """Add per-book statistics into an aggregate total.

        :param total: Aggregate statistics object to update in place.
        :param item: Per-book statistics object to add.
        """
        total.saved += item.saved
        total.ignored += item.ignored
        total.missing += item.missing
        total.duplicates += item.duplicates
        total.filtered_by_size += item.filtered_by_size
        total.filtered_by_dimensions += item.filtered_by_dimensions
        total.filtered_by_aspect_ratio += item.filtered_by_aspect_ratio

    def prepare_output_directory(self, output_dir: str, clean: bool = True) -> None:
        """Create and optionally clean the target output directory.

        :param output_dir: Output directory path.
        :param clean: Whether to remove any existing directory contents first.
        :raises OutputDirectoryError: When directory creation or cleanup fails.
        """
        try:
            if clean and os.path.exists(output_dir):
                shutil.rmtree(output_dir)
            os.makedirs(output_dir, exist_ok=True)
            self.logger.debug(f"Prepared output directory: {output_dir}")
        except OSError as exc:
            raise OutputDirectoryError(output_dir, str(exc)) from exc

    def record_extracted_hash(self, img_hash: str, update_cache: bool = True) -> None:
        """Record an extracted image hash for deduplication tracking.

        :param img_hash: SHA256 digest of the image.
        :param update_cache: Whether to also insert the hash into the persistent cache.
        """
        self._get_extracted_hashes().add(img_hash)
        if update_cache and self.hash_cache:
            self.hash_cache.add(img_hash)

    def save_image(
        self,
        data: bytes,
        output_dir: str,
        index: int,
        extension: str,
        classification: str = "page",
        img_hash: Optional[str] = None,
    ) -> str:
        """Write an image payload to disk and register its hash.

        :param data: Raw image bytes.
        :param output_dir: Destination directory path.
        :param index: Zero-based sequential output index.
        :param extension: File extension including leading dot.
        :param classification: Image role label used in filename.
        :param img_hash: Optional precomputed SHA256 hash.
        :return: Full path of the saved image file.
        """
        filename = f"{index:04}_{classification}{extension}"
        output_path = os.path.join(output_dir, filename)

        with open(output_path, "wb") as handle:
            handle.write(data)

        digest = img_hash if img_hash is not None else self.hash_bytes_sha256(data)
        self.record_extracted_hash(digest, update_cache=True)

        self.logger.debug(f"Saved: {filename} ({len(data)} bytes)")
        return output_path

    def reset_extraction_state(self) -> None:
        """Reset per-thread state before extracting a new book."""
        self._thread_state.extracted_hashes = set()
        self._thread_state.last_debug_order = None

    def set_last_debug_order(self, debug_order: Optional[Dict[str, Any]]) -> None:
        """Store the latest debug-order payload in thread-local state.

        :param debug_order: Order debug payload dictionary or ``None``.
        """
        self._thread_state.last_debug_order = debug_order

    def get_last_debug_order(self) -> Optional[Dict[str, Any]]:
        """Retrieve the latest debug-order payload recorded on the current thread.

        :return: Order debug payload dictionary or ``None``.
        """
        return getattr(self._thread_state, "last_debug_order", None)

    def _get_extracted_hashes(self) -> Set[str]:
        """Get per-thread extracted hash set.

        :return: Mutable set for current thread.
        """
        hashes = getattr(self._thread_state, "extracted_hashes", None)
        if hashes is None:
            hashes = set()
            self._thread_state.extracted_hashes = hashes
        return hashes

    def print_stats(self, stats: ExtractionStats, prefix: str = "") -> None:
        """Print a human-readable summary of extraction statistics.

        :param stats: Extraction statistics to display.
        :param prefix: Optional leading indentation prefix for each line.
        """
        print(f"{prefix}Total images extracted: {stats.saved}")
        if stats.ignored > 0:
            print(f"{prefix}{stats.ignored} image(s) ignored by hash.")
        if stats.duplicates > 0:
            print(f"{prefix}{stats.duplicates} duplicate image(s) skipped.")
        if stats.filtered_by_size > 0:
            print(f"{prefix}{stats.filtered_by_size} image(s) filtered by size.")
        if stats.filtered_by_dimensions > 0:
            print(f"{prefix}{stats.filtered_by_dimensions} image(s) filtered by dimensions.")
        if stats.filtered_by_aspect_ratio > 0:
            print(f"{prefix}{stats.filtered_by_aspect_ratio} image(s) filtered by aspect ratio.")
        if stats.missing > 0:
            print(f"{prefix}{stats.missing} image(s) not found.")
        else:
            print(f"{prefix}No missing images.")

    def build_manifest(self, file_path: str, output_dir: str) -> ExtractionManifest:
        """Build an extraction manifest.

        :param file_path: Source ebook path.
        :param output_dir: Output directory path.
        :return: Manifest instance.
        """
        metadata = self.extract_metadata(file_path)
        manifest = ExtractionManifest.create(file_path, output_dir)
        manifest.title = metadata.title
        manifest.author = metadata.author
        manifest.publisher = metadata.publisher
        manifest.language = metadata.language
        return manifest

    def add_manifest_item(
        self,
        manifest: ExtractionManifest,
        index: int,
        filename: str,
        source_ref: str,
        image_hash: str,
        metrics: ImageMetrics,
        classification: str,
    ) -> None:
        """Append image item to manifest.

        :param manifest: Manifest object.
        :param index: Sequential output index.
        :param filename: Output filename.
        :param source_ref: Source path or record.
        :param image_hash: SHA256 hash.
        :param metrics: Parsed metrics.
        :param classification: Image role.
        """
        manifest.add_item(
            ImageManifestItem(
                index=index,
                filename=filename,
                source_ref=source_ref,
                image_hash=image_hash,
                bytes_size=metrics.size_bytes,
                width=metrics.width,
                height=metrics.height,
                classification=classification,
                mime_type=metrics.mime_type,
            )
        )

    def finalize_book_output(
        self,
        output_dir: str,
        manifest: Optional[ExtractionManifest],
        debug_order: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Finalize output files for a single book.

        :param output_dir: Output directory.
        :param manifest: Manifest payload.
        :param debug_order: Optional order debug payload.
        """
        self.set_last_debug_order(debug_order)
        if manifest and self.write_debug_order:
            manifest.debug_order = debug_order or {}
        if manifest and self.write_manifest:
            save_manifest(manifest, output_dir)
        elif self.write_debug_order:
            save_debug_order(debug_order or {}, output_dir)
        if self.archive_format:
            try:
                if self.archive_format in {"cbz", "cbr"}:
                    export_directory_as_comic_archive(output_dir, self.archive_format)
                elif self.archive_format == "pdf":
                    export_directory_as_pdf(output_dir)
            except ValueError as exc:
                self.logger.warning(f"Skipping archive export for {output_dir}: {exc}")

    @abstractmethod
    def find_files(self, directory: str, recursive: bool = False) -> List[str]:
        """Discover supported ebook files in a directory.

        :param directory: Root directory to search.
        :param recursive: Whether to traverse subdirectories recursively.
        :return: Sorted list of matching ebook file paths.
        """

    @abstractmethod
    def extract_images(
        self,
        file_path: str,
        output_dir: str,
        dry_run: bool = False,
    ) -> ExtractionStats:
        """Extract images from a single ebook file.

        :param file_path: Source ebook file path.
        :param output_dir: Destination directory for extracted images.
        :param dry_run: When ``True``, simulate extraction without writing files.
        :return: Extraction statistics for the processed book.
        """

    @abstractmethod
    def extract_metadata(self, file_path: str) -> BookMetadata:
        """Extract bibliographic metadata from an ebook file.

        :param file_path: Source ebook file path.
        :return: Extracted metadata object.
        """

    def _get_progress_iterator(self, iterable, total: int, desc: str):
        """Wrap an iterable with a progress bar when enabled.

        :param iterable: Sequence to iterate over.
        :param total: Total number of items.
        :param desc: Progress bar description label.
        :return: Original iterable or tqdm-wrapped iterator.
        """
        if self.show_progress:
            return tqdm(iterable, total=total, desc=desc, unit="file")
        return iterable

    def _resolve_output_dir(
        self,
        directory: str,
        file_path: str,
        output_base_dir: Optional[str] = None,
    ) -> str:
        """Compute a collision-safe output directory path for an ebook file.

        :param directory: Root search directory.
        :param file_path: Path to the ebook file being extracted.
        :param output_base_dir: Optional base directory where outputs should be placed.
        :return: Destination directory path for the book's extracted images.
        """
        file_name = os.path.splitext(os.path.basename(file_path))[0]
        file_parent = os.path.dirname(file_path)
        if output_base_dir:
            rel_parent = os.path.relpath(file_parent, directory)
            if rel_parent == ".":
                return os.path.join(output_base_dir, file_name)
            return os.path.join(output_base_dir, rel_parent, file_name)
        return os.path.join(file_parent, file_name)

    def extract_from_directory(
        self,
        directory: str,
        recursive: bool = False,
        dry_run: bool = False,
        output_base_dir: Optional[str] = None,
        **extract_kwargs: Any,
    ) -> Dict[str, ExtractionStats]:
        """Extract images from all supported ebooks found in a directory.

        :param directory: Directory containing ebook files.
        :param recursive: Whether to search subdirectories recursively.
        :param dry_run: When ``True``, simulate extraction without writing files.
        :param output_base_dir: Optional base directory for extracted output folders.
        :param extract_kwargs: Additional format-specific keyword arguments for :meth:`extract_images`.
        :return: Mapping of ebook file paths to their extraction statistics.
        """
        files = self.find_files(directory, recursive)

        if not files:
            self.logger.info("No supported files found.")
            return {}

        self.logger.info(f"{len(files)} file(s) found")
        for file_path in files:
            self.logger.info(f"  - {os.path.basename(file_path)}")

        results: Dict[str, ExtractionStats] = {}
        total_stats = ExtractionStats()

        if self.parallelism > 1:
            futures = {}
            with ThreadPoolExecutor(max_workers=self.parallelism) as executor:
                for file_path in files:
                    future = executor.submit(
                        self._extract_single_file,
                        directory,
                        file_path,
                        dry_run,
                        output_base_dir,
                        extract_kwargs,
                    )
                    futures[future] = file_path
                for future in as_completed(futures):
                    file_path, stats, _ = future.result()
                    results[file_path] = stats
                    self.accumulate_stats(total_stats, stats)
        else:
            file_iterator = self._get_progress_iterator(files, len(files), "Extracting")
            for file_path in file_iterator:
                _, stats, output_dir = self._extract_single_file(
                    directory,
                    file_path,
                    dry_run,
                    output_base_dir,
                    extract_kwargs,
                )
                results[file_path] = stats
                self.accumulate_stats(total_stats, stats)

                if not self.show_progress:
                    self.print_stats(stats, prefix="  ")
                    print(f"  Extraction completed for: {output_dir}")

        print("\n=== TOTAL STATISTICS ===")
        print(f"Files processed: {len(files)}")
        self.print_stats(total_stats)

        if self.hash_cache and not dry_run:
            self.hash_cache.save()

        return results

    def _extract_single_file(
        self,
        directory: str,
        file_path: str,
        dry_run: bool,
        output_base_dir: Optional[str] = None,
        extract_kwargs: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, ExtractionStats, str]:
        """Extract one file and return its path, stats, and output directory.

        :param directory: Search base directory.
        :param file_path: Ebook path.
        :param dry_run: Dry run flag.
        :param output_base_dir: Optional output base directory.
        :param extract_kwargs: Optional extra kwargs passed to :meth:`extract_images`.
        :return: Tuple of file path, extraction statistics, and resolved output directory.
        """
        output_dir = self._resolve_output_dir(directory, file_path, output_base_dir)

        if not self.show_progress:
            self.logger.info(f"Processing: {os.path.basename(file_path)}")

        if dry_run:
            print(f"[DRY RUN] Would extract to: {output_dir}")

        self.reset_extraction_state()

        kwargs = extract_kwargs or {}
        stats = self.extract_images(file_path, output_dir, dry_run, **kwargs)
        return file_path, stats, output_dir
