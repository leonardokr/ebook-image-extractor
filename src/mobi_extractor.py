"""MOBI Image Extractor.

Extracts images from MOBI, AZW, and AZW3 files with reading order support.
"""

import logging
import os
import re
import struct
from typing import Dict, List, Optional, Set, Tuple

from .base_extractor import BaseExtractor, BookMetadata, ExtractionStats
from .exceptions import (
    CorruptedFileError,
    ExtractionError,
    InvalidFileError,
    OutputDirectoryError,
)
from .image_analysis import classify_image, parse_image_metrics


class MobiImageExtractor(BaseExtractor):
    """Extract images from MOBI and AZW files with filtering and organization."""

    SUPPORTED_EXTENSIONS: Set[str] = {".mobi", ".azw", ".azw3"}

    IMAGE_EXTENSIONS: Set[str] = {
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
        ".bmp",
    }

    MOBI_MAGIC = b"BOOKMOBI"
    PALMDOC_MAGIC = b"TEXtREAd"

    COMPRESSION_NONE = 1
    COMPRESSION_PALMDOC = 2
    COMPRESSION_HUFF = 17480

    EXTH_TYPES = {
        100: "author",
        101: "publisher",
        103: "description",
        104: "isbn",
        105: "subject",
        106: "publishdate",
        109: "rights",
        201: "cover_offset",
        202: "thumb_offset",
        503: "title",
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
        """Initialize the MOBI image extractor.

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

    def find_files(self, directory: str, recursive: bool = False) -> List[str]:
        """Find MOBI, AZW, and AZW3 files inside a directory.

        :param directory: Root directory to scan.
        :param recursive: Whether to scan subdirectories recursively.
        :return: Sorted list of matching file paths.
        """
        mobi_files = []
        if recursive:
            for root, _, files in os.walk(directory):
                for file_name in files:
                    if any(
                        file_name.lower().endswith(ext)
                        for ext in self.SUPPORTED_EXTENSIONS
                    ):
                        mobi_files.append(os.path.join(root, file_name))
        else:
            for file_name in os.listdir(directory):
                if any(
                    file_name.lower().endswith(ext)
                    for ext in self.SUPPORTED_EXTENSIONS
                ):
                    mobi_files.append(os.path.join(directory, file_name))
        return sorted(mobi_files)

    def find_mobi_files(self, directory: str) -> List[str]:
        """Find MOBI/AZW files directly inside a directory without recursion.

        :param directory: Directory to scan.
        :return: Sorted list of matching file paths.
        """
        return self.find_files(directory, recursive=False)

    def _is_image_data(self, data: bytes) -> bool:
        """Check whether binary record data starts with a known image signature.

        :param data: Raw PDB record bytes.
        :return: ``True`` when the payload matches a supported image signature.
        """
        if len(data) < 8:
            return False

        if data.startswith(b"\xff\xd8\xff"):
            return True
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return True
        if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
            return True
        if data.startswith(b"BM") and len(data) > 14:
            return True
        if len(data) > 12 and data[8:12] == b"WEBP":
            return True

        return False

    def _get_image_extension(self, data: bytes) -> str:
        """Detect canonical file extension from image signature bytes.

        :param data: Raw image bytes.
        :return: Extension with leading dot.
        """
        if data.startswith(b"\xff\xd8\xff"):
            return ".jpg"
        if data.startswith(b"\x89PNG"):
            return ".png"
        if data.startswith(b"GIF8"):
            return ".gif"
        if data.startswith(b"BM"):
            return ".bmp"
        if len(data) > 12 and data[8:12] == b"WEBP":
            return ".webp"
        return ".jpg"

    def _read_pdb_header(self, data: bytes) -> Dict:
        """Parse the 78-byte PalmDB container header.

        :param data: Full MOBI file bytes.
        :return: Dictionary of parsed PalmDB header fields.
        :raises CorruptedFileError: When the file is shorter than 78 bytes.
        """
        if len(data) < 78:
            raise CorruptedFileError("", "File too small for PDB header")

        return {
            "name": data[0:32].rstrip(b"\x00").decode("latin-1", errors="ignore"),
            "attributes": struct.unpack(">H", data[32:34])[0],
            "version": struct.unpack(">H", data[34:36])[0],
            "creation_time": struct.unpack(">L", data[36:40])[0],
            "modification_time": struct.unpack(">L", data[40:44])[0],
            "backup_time": struct.unpack(">L", data[44:48])[0],
            "modification_number": struct.unpack(">L", data[48:52])[0],
            "app_info_offset": struct.unpack(">L", data[52:56])[0],
            "sort_info_offset": struct.unpack(">L", data[56:60])[0],
            "type": data[60:64],
            "creator": data[64:68],
            "unique_id_seed": struct.unpack(">L", data[68:72])[0],
            "next_record_list": struct.unpack(">L", data[72:76])[0],
            "num_records": struct.unpack(">H", data[76:78])[0],
        }

    def _read_pdb_records(self, data: bytes) -> List[Tuple[int, int]]:
        """Read PalmDB record byte-range offsets from file bytes.

        :param data: Full MOBI file bytes.
        :return: List of ``(start, end)`` byte offset tuples.
        """
        if len(data) < 78:
            return []

        num_records = struct.unpack(">H", data[76:78])[0]

        record_offsets = []
        for i in range(num_records):
            offset_pos = 78 + (i * 8)
            if offset_pos + 4 <= len(data):
                offset = struct.unpack(">L", data[offset_pos : offset_pos + 4])[0]
                record_offsets.append(offset)

        records = []
        for i, start in enumerate(record_offsets):
            raw_end = (
                record_offsets[i + 1] if i + 1 < len(record_offsets) else len(data)
            )
            end = min(raw_end, len(data))
            if start < end and start < len(data):
                records.append((start, end))

        return records

    def _read_palmdoc_header(self, data: bytes, record0_start: int) -> Dict:
        """Parse the 16-byte PalmDOC header at the start of record 0.

        :param data: Full MOBI file bytes.
        :param record0_start: Byte offset of record 0.
        :return: Dictionary of PalmDOC header fields, or empty dict if truncated.
        """
        if len(data) < record0_start + 16:
            return {}

        return {
            "compression": struct.unpack(">H", data[record0_start : record0_start + 2])[
                0
            ],
            "text_length": struct.unpack(
                ">L", data[record0_start + 4 : record0_start + 8]
            )[0],
            "record_count": struct.unpack(
                ">H", data[record0_start + 8 : record0_start + 10]
            )[0],
            "record_size": struct.unpack(
                ">H", data[record0_start + 10 : record0_start + 12]
            )[0],
            "encryption_type": struct.unpack(
                ">H", data[record0_start + 12 : record0_start + 14]
            )[0],
        }

    def _read_mobi_header(self, data: bytes, record0_start: int) -> Dict:
        """Parse the MOBI header following the PalmDOC header in record 0.

        :param data: Full MOBI file bytes.
        :param record0_start: Byte offset of record 0.
        :return: Dictionary of parsed MOBI header fields, or empty dict if absent.
        """
        mobi_start = record0_start + 16

        if len(data) < mobi_start + 132:
            return {}

        if data[mobi_start : mobi_start + 4] != b"MOBI":
            return {}

        header = {
            "identifier": data[mobi_start : mobi_start + 4],
            "header_length": struct.unpack(">L", data[mobi_start + 4 : mobi_start + 8])[
                0
            ],
            "mobi_type": struct.unpack(">L", data[mobi_start + 8 : mobi_start + 12])[0],
            "text_encoding": struct.unpack(
                ">L", data[mobi_start + 12 : mobi_start + 16]
            )[0],
            "unique_id": struct.unpack(">L", data[mobi_start + 16 : mobi_start + 20])[
                0
            ],
            "file_version": struct.unpack(
                ">L", data[mobi_start + 20 : mobi_start + 24]
            )[0],
            "first_non_book_index": struct.unpack(
                ">L", data[mobi_start + 80 : mobi_start + 84]
            )[0],
            "full_name_offset": struct.unpack(
                ">L", data[mobi_start + 84 : mobi_start + 88]
            )[0],
            "full_name_length": struct.unpack(
                ">L", data[mobi_start + 88 : mobi_start + 92]
            )[0],
            "language": struct.unpack(">L", data[mobi_start + 92 : mobi_start + 96])[0],
            "first_image_index": struct.unpack(
                ">L", data[mobi_start + 108 : mobi_start + 112]
            )[0],
        }

        if header["header_length"] >= 132:
            header["exth_flags"] = struct.unpack(
                ">L", data[mobi_start + 128 : mobi_start + 132]
            )[0]

        return header

    def _read_exth_header(
        self, data: bytes, record0_start: int, mobi_header_length: int
    ) -> Dict:
        """Parse EXTH extended metadata records following the MOBI header.

        :param data: Full MOBI file bytes.
        :param record0_start: Byte offset of record 0.
        :param mobi_header_length: Byte length of the MOBI header.
        :return: Dictionary of recognized EXTH metadata fields.
        """
        exth_start = record0_start + 16 + mobi_header_length

        if len(data) < exth_start + 12:
            return {}

        if data[exth_start : exth_start + 4] != b"EXTH":
            return {}

        exth_count = struct.unpack(">L", data[exth_start + 8 : exth_start + 12])[0]

        exth_data: Dict = {}
        pos = exth_start + 12

        for _ in range(exth_count):
            if pos + 8 > len(data):
                break

            record_type = struct.unpack(">L", data[pos : pos + 4])[0]
            record_length = struct.unpack(">L", data[pos + 4 : pos + 8])[0]

            if record_length < 8 or pos + record_length > len(data):
                break

            value_data = data[pos + 8 : pos + record_length]

            if record_type in self.EXTH_TYPES:
                field_name = self.EXTH_TYPES[record_type]
                if record_type in (201, 202):
                    if len(value_data) >= 4:
                        exth_data[field_name] = struct.unpack(">L", value_data[:4])[0]
                else:
                    exth_data[field_name] = value_data.decode("utf-8", errors="ignore")

            pos += record_length

        return exth_data

    def _decompress_palmdoc(self, data: bytes) -> bytes:
        """Decompress one PalmDOC LZ77-compressed text record.

        :param data: Compressed record bytes.
        :return: Decompressed text bytes.
        """
        result = bytearray()
        i = 0
        while i < len(data):
            byte = data[i]
            i += 1

            if byte == 0:
                result.append(byte)
            elif 1 <= byte <= 8:
                result.extend(data[i : i + byte])
                i += byte
            elif byte <= 0x7F:
                result.append(byte)
            elif byte <= 0xBF:
                if i >= len(data):
                    break
                next_byte = data[i]
                i += 1
                distance = ((byte << 8) | next_byte) >> 3 & 0x7FF
                length = (next_byte & 0x07) + 3
                if distance == 0:
                    continue
                for _ in range(length):
                    if 0 < distance <= len(result):
                        result.append(result[-distance])
                    else:
                        break
            else:
                result.append(ord(" "))
                result.append(byte ^ 0x80)

        return bytes(result)

    def _find_first_image_record(
        self, data: bytes, records: List[Tuple[int, int]]
    ) -> int:
        """Locate the index of the first record containing image data.

        :param data: Full MOBI file bytes.
        :param records: List of ``(start, end)`` record offsets.
        :return: Record index of the first image, or ``len(records)`` if none found.
        """
        for i, (start, end) in enumerate(records):
            if start < len(data) and end <= len(data):
                if self._is_image_data(data[start:end]):
                    return i
        return len(records)

    def _resolve_valid_first_image_index(
        self, first_image_index: int, records_count: int
    ) -> int:
        """Validate a MOBI header ``first_image_index`` against record bounds.

        :param first_image_index: Header value for first image record index.
        :param records_count: Total number of PalmDB records.
        :return: Valid index or ``0`` when unset or out of bounds.
        """
        if 0 < first_image_index < records_count:
            return first_image_index
        return 0

    def _extract_text_content(
        self,
        data: bytes,
        records: List[Tuple[int, int]],
        palmdoc_header: Dict,
        mobi_header: Dict,
    ) -> bytes:
        """Extract and decompress HTML text records from a MOBI file.

        :param data: Full MOBI file bytes.
        :param records: List of ``(start, end)`` record offsets.
        :param palmdoc_header: Parsed PalmDOC header dictionary.
        :param mobi_header: Parsed MOBI header dictionary.
        :return: Concatenated raw HTML text bytes.
        """
        compression = palmdoc_header.get("compression", 1)
        record_count = palmdoc_header.get("record_count", 0)

        text_content = bytearray()

        if isinstance(record_count, int) and record_count > 0:
            text_record_end = min(1 + record_count, len(records))
        else:
            text_record_end = self._find_first_image_record(data, records)

        for i in range(1, text_record_end):
            if i >= len(records):
                break

            start, end = records[i]
            if start >= len(data) or end > len(data):
                continue

            record_data = data[start:end]

            if compression == self.COMPRESSION_PALMDOC:
                try:
                    decompressed = self._decompress_palmdoc(record_data)
                    text_content.extend(decompressed)
                except Exception:
                    text_content.extend(record_data)
            elif compression == self.COMPRESSION_NONE:
                text_content.extend(record_data)

        return bytes(text_content)

    def _extract_image_order_from_html(self, html_content: bytes) -> List[int]:
        """Extract image record indices from HTML content in reading order.

        :param html_content: Raw decompressed MOBI HTML bytes.
        :return: Deduplicated list of referenced image indices in reading order.
        """
        image_order = []
        seen = set()
        tag_pattern = rb"<img\b[^>]*>"
        value_patterns = [
            rb'src=["\']?[^"\'>]*?(?:image|cover|thumb)0*(\d+)\.\w+["\']?',
            rb'src=["\']?kindle:embed:0*(\d+)(?:\?[^"\']*)?["\']?',
            rb'recindex=["\']?0*(\d+)["\']?',
        ]

        for tag_match in re.finditer(tag_pattern, html_content, re.IGNORECASE):
            tag = tag_match.group(0)
            for pattern in value_patterns:
                match = re.search(pattern, tag, re.IGNORECASE)
                if not match:
                    continue
                try:
                    record_idx = int(match.group(1))
                    if record_idx not in seen:
                        seen.add(record_idx)
                        image_order.append(record_idx)
                except (ValueError, IndexError):
                    pass
                break

        return image_order

    def _get_image_records_in_order(
        self,
        data: bytes,
        records: List[Tuple[int, int]],
        html_order: Optional[List[int]] = None,
        first_image_index: int = 0,
    ) -> List[Tuple[int, bytes]]:
        """Get image records in reading order using absolute or relative index mapping.

        :param data: Full MOBI file bytes.
        :param records: List of ``(start, end)`` record offsets.
        :param html_order: Optional sequence of image indices extracted from HTML.
        :param first_image_index: First image record index from MOBI header.
        :return: Ordered list of ``(record_index, image_bytes)`` tuples.
        """
        image_map: Dict[int, bytes] = {}
        for i, (start, end) in enumerate(records):
            if start >= len(data) or end > len(data):
                continue

            record_data = data[start:end]

            if self._is_image_data(record_data):
                image_map[i] = record_data

        image_records = []
        seen = set()
        sorted_image_indices = sorted(image_map)

        inferred_first_image_index = self._resolve_valid_first_image_index(
            first_image_index, len(records)
        )
        if inferred_first_image_index <= 0 and sorted_image_indices:
            inferred_first_image_index = sorted_image_indices[0]

        if html_order:
            strategies = [("absolute", 0)]
            if inferred_first_image_index > 0:
                prefer_zero_based = any(idx == 0 for idx in html_order)
                if prefer_zero_based:
                    strategies.extend(
                        [
                            ("relative0", inferred_first_image_index),
                            ("relative1", inferred_first_image_index),
                        ]
                    )
                else:
                    strategies.extend(
                        [
                            ("relative1", inferred_first_image_index),
                            ("relative0", inferred_first_image_index),
                        ]
                    )

            best_strategy = ("absolute", 0)
            best_match_count = -1
            for strategy, base in strategies:
                local_seen = set()
                for ref_idx in html_order:
                    if strategy == "absolute":
                        candidate = ref_idx
                    elif strategy == "relative0":
                        candidate = base + ref_idx
                    else:
                        candidate = base + ref_idx - 1

                    if candidate in image_map:
                        local_seen.add(candidate)

                match_count = len(local_seen)
                if match_count > best_match_count:
                    best_match_count = match_count
                    best_strategy = (strategy, base)

            strategy, base = best_strategy
            for ref_idx in html_order:
                if strategy == "absolute":
                    candidate = ref_idx
                elif strategy == "relative0":
                    candidate = base + ref_idx
                else:
                    candidate = base + ref_idx - 1

                if candidate in image_map and candidate not in seen:
                    seen.add(candidate)
                    image_records.append((candidate, image_map[candidate]))

        for record_idx in sorted_image_indices:
            if record_idx in seen:
                continue
            if (
                inferred_first_image_index > 0
                and record_idx < inferred_first_image_index
            ):
                continue
            seen.add(record_idx)
            image_records.append((record_idx, image_map[record_idx]))

        return image_records

    def _resolve_cover_record_index(
        self,
        exth_data: Dict,
        first_image_index: int,
        records_count: int,
    ) -> Optional[int]:
        """Compute the cover image PDB record index from EXTH metadata.

        :param exth_data: Parsed EXTH metadata dictionary.
        :param first_image_index: Validated first image record index.
        :param records_count: Total number of PalmDB records.
        :return: Cover record index or ``None`` when unavailable.
        """
        cover_offset = exth_data.get("cover_offset")
        if cover_offset is None or cover_offset == 0xFFFFFFFF:
            return None
        if first_image_index <= 0:
            return None
        cover_record_idx = first_image_index + cover_offset
        if 0 <= cover_record_idx < records_count:
            return cover_record_idx
        return None

    def extract_metadata(self, file_path: str) -> BookMetadata:
        """Extract title, author, publisher, and cover image from a MOBI/AZW file.

        :param file_path: Path to the MOBI/AZW file.
        :return: Populated :class:`BookMetadata` object.
        """
        metadata = BookMetadata()

        try:
            with open(file_path, "rb") as handle:
                data = handle.read()

            if (
                self.MOBI_MAGIC not in data[:100]
                and self.PALMDOC_MAGIC not in data[:100]
            ):
                return metadata

            records = self._read_pdb_records(data)
            if not records:
                return metadata

            record0_start = records[0][0]
            mobi_header = self._read_mobi_header(data, record0_start)

            if not mobi_header:
                return metadata

            if mobi_header.get("full_name_offset") and mobi_header.get(
                "full_name_length"
            ):
                name_start = record0_start + mobi_header["full_name_offset"]
                name_end = name_start + mobi_header["full_name_length"]
                if name_end <= len(data):
                    metadata.title = data[name_start:name_end].decode(
                        "utf-8", errors="ignore"
                    )

            if mobi_header.get("exth_flags", 0) & 0x40:
                exth_data = self._read_exth_header(
                    data, record0_start, mobi_header["header_length"]
                )

                if exth_data.get("title"):
                    metadata.title = exth_data["title"]
                if exth_data.get("author"):
                    metadata.author = exth_data["author"]
                if exth_data.get("publisher"):
                    metadata.publisher = exth_data["publisher"]

                first_image = self._resolve_valid_first_image_index(
                    mobi_header.get("first_image_index", 0), len(records)
                )
                cover_record_idx = self._resolve_cover_record_index(
                    exth_data, first_image, len(records)
                )
                if cover_record_idx is not None:
                    start, end = records[cover_record_idx]
                    if start < len(data) and end <= len(data):
                        cover_data = data[start:end]
                        if self._is_image_data(cover_data):
                            metadata.cover_image = cover_data

        except Exception as exc:
            self.logger.warning(f"Could not extract metadata from {file_path}: {exc}")

        return metadata

    def extract_images(
        self, file_path: str, output_dir: str, dry_run: bool = False
    ) -> ExtractionStats:
        """Extract images from a single MOBI, AZW, or AZW3 file.

        :param file_path: Source MOBI/AZW file path.
        :param output_dir: Destination directory for extracted images.
        :param dry_run: When ``True``, simulate extraction without writing files.
        :return: Extraction statistics for the processed book.
        :raises InvalidFileError: When the file is not a valid or unencrypted MOBI file.
        :raises CorruptedFileError: When the PDB record table is missing or empty.
        :raises OutputDirectoryError: When creating or cleaning ``output_dir`` fails.
        :raises ExtractionError: When an unexpected extraction failure occurs.
        """
        stats = ExtractionStats()
        manifest = None

        try:
            with open(file_path, "rb") as handle:
                data = handle.read()

            if (
                self.MOBI_MAGIC not in data[:100]
                and self.PALMDOC_MAGIC not in data[:100]
            ):
                raise InvalidFileError(file_path, "MOBI")

            records = self._read_pdb_records(data)
            if not records:
                raise CorruptedFileError(file_path, "No PDB records found")

            self.logger.debug(f"Found {len(records)} PDB records")

            record0_start = records[0][0]
            palmdoc_header = self._read_palmdoc_header(data, record0_start)
            if palmdoc_header.get("encryption_type", 0) != 0:
                raise InvalidFileError(
                    file_path,
                    "MOBI",
                    "DRM-protected or encrypted MOBI files are not supported",
                )

            mobi_header = self._read_mobi_header(data, record0_start)
            raw_first_image_index = (
                mobi_header.get("first_image_index", 0) if mobi_header else 0
            )
            valid_first_image_index = self._resolve_valid_first_image_index(
                raw_first_image_index, len(records)
            )
            debug_order = {
                "mode": "mobi",
                "first_image_index": valid_first_image_index,
                "html_refs": [],
                "resolved_record_indices": [],
                "saved_mappings": [],
            }

            exth_data: Dict = {}
            if mobi_header and (mobi_header.get("exth_flags", 0) & 0x40):
                exth_data = self._read_exth_header(
                    data, record0_start, mobi_header["header_length"]
                )

            html_order = None
            if palmdoc_header and mobi_header:
                try:
                    html_content = self._extract_text_content(
                        data, records, palmdoc_header, mobi_header
                    )
                    if html_content:
                        html_order = self._extract_image_order_from_html(html_content)
                        debug_order["html_refs"] = html_order.copy()
                        self.logger.debug(
                            f"Found {len(html_order)} images in HTML reading order"
                        )
                except Exception as exc:
                    self.logger.warning(f"Could not extract HTML order: {exc}")

            image_records = self._get_image_records_in_order(
                data, records, html_order, valid_first_image_index
            )
            debug_order["resolved_record_indices"] = [idx for idx, _ in image_records]
            inferred_first = valid_first_image_index
            if inferred_first <= 0 and image_records:
                inferred_first = min(idx for idx, _ in image_records)
            cover_record_idx = self._resolve_cover_record_index(
                exth_data, inferred_first, len(records)
            )

            self.logger.info(f"Found {len(image_records)} images in MOBI file")
            if not dry_run and (
                self.write_manifest or self.write_debug_order or self.archive_format
            ):
                manifest = self.build_manifest(file_path, output_dir)

            if dry_run:
                for idx, record_data in image_records:
                    metrics = parse_image_metrics(record_data)
                    img_hash = self.hash_bytes_sha256(record_data)
                    should_skip, reason = self.should_skip_image(
                        record_data, img_hash, metrics
                    )
                    if not should_skip:
                        self.record_extracted_hash(img_hash, update_cache=False)
                        stats.saved += 1
                    else:
                        self.record_skip_reason(stats, reason)
                self.set_last_debug_order(debug_order)
                return stats

            self.prepare_output_directory(output_dir)

            for idx, record_data in image_records:
                metrics = parse_image_metrics(record_data)
                img_hash = self.hash_bytes_sha256(record_data)
                should_skip, reason = self.should_skip_image(
                    record_data, img_hash, metrics
                )

                if should_skip:
                    self.record_skip_reason(stats, reason)
                    continue

                ext = self._get_image_extension(record_data)
                classification = classify_image(
                    metrics, is_cover=(cover_record_idx is not None and idx == cover_record_idx)
                )
                output_path = self.save_image(
                    record_data,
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
                        source_ref=f"record:{idx}",
                        image_hash=img_hash,
                        metrics=metrics,
                        classification=classification,
                    )
                debug_order["saved_mappings"].append(
                    {
                        "record_index": idx,
                        "output_index": stats.saved,
                        "output_file": os.path.basename(output_path),
                    }
                )
                stats.saved += 1

            self.finalize_book_output(output_dir, manifest, debug_order)

        except (InvalidFileError, CorruptedFileError, OutputDirectoryError):
            raise
        except Exception as exc:
            raise ExtractionError(file_path, str(exc)) from exc

        return stats

    def extract_images_from_mobi(
        self, mobi_path: str, output_dir: str
    ) -> Dict[str, int]:
        """Extract images from a single MOBI file and return statistics as a dictionary.

        :param mobi_path: Source MOBI/AZW file path.
        :param output_dir: Destination directory for extracted images.
        :return: Statistics dictionary.
        """
        self.reset_extraction_state()
        stats = self.extract_images(mobi_path, output_dir)
        return stats.to_dict()

    def extract_from_directory(
        self,
        directory: str,
        recursive: bool = False,
        dry_run: bool = False,
        output_base_dir: Optional[str] = None,
    ) -> Dict[str, ExtractionStats]:
        """Extract images from all MOBI/AZW files in a directory.

        :param directory: Directory containing MOBI/AZW files.
        :param recursive: Whether to search subdirectories recursively.
        :param dry_run: When ``True``, simulate extraction without writing files.
        :param output_base_dir: Optional base directory for extracted output folders.
        :return: Mapping of MOBI/AZW file paths to their extraction statistics.
        """
        return super().extract_from_directory(
            directory,
            recursive=recursive,
            dry_run=dry_run,
            output_base_dir=output_base_dir,
        )
