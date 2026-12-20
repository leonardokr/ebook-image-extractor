"""
Unit tests for eBook Image Extractors (EPUB and MOBI).
"""

import io
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import main as cli_main
from src.epub_extractor import EPUBImageExtractor
from src.exceptions import InvalidFileError
from src.mobi_extractor import MobiImageExtractor
from src.image_analysis import ImageMetrics, parse_image_metrics, classify_image
from src.archive_exporter import export_directory_as_comic_archive
from src.hash_cache import HashCache
from src.pdf_exporter import export_directory_as_pdf


class TestEPUBImageExtractor(unittest.TestCase):
    """Tests for EPUBImageExtractor class."""

    def setUp(self):
        """Initial test setup."""
        self.extractor = EPUBImageExtractor()
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        """Cleanup after tests."""
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir)

    def test_initialization(self):
        """Test class initialization."""
        self.assertIsInstance(self.extractor.ignored_hashes, set)
        self.assertTrue(len(self.extractor.ignored_hashes) >= 3)

    def test_hash_bytes_sha256(self):
        """Test SHA256 hash calculation."""
        test_data = b"test data"
        expected_hash = (
            "916f0027a575074ce72a331777c3478d6513f786a591bd892da1a577bf2335f9"
        )
        result = self.extractor.hash_bytes_sha256(test_data)
        self.assertEqual(result, expected_hash)

    def test_normalize_path(self):
        """Test path normalization."""
        base_path = "OEBPS/chapter1.xhtml"
        relative_path = "../Images/image1.jpg"
        result = self.extractor.normalize_path(base_path, relative_path)
        expected = "Images/image1.jpg"
        self.assertEqual(result, expected)

    def test_add_ignored_hash(self):
        """Test adding hash to ignore list."""
        initial_count = len(self.extractor.ignored_hashes)
        test_hash = "test_hash_123"
        self.extractor.add_ignored_hash(test_hash)

        self.assertEqual(len(self.extractor.ignored_hashes), initial_count + 1)
        self.assertIn(test_hash, self.extractor.ignored_hashes)

    def test_remove_ignored_hash(self):
        """Test removing hash from ignore list."""
        test_hash = "test_hash_456"
        self.extractor.add_ignored_hash(test_hash)
        initial_count = len(self.extractor.ignored_hashes)

        self.extractor.remove_ignored_hash(test_hash)

        self.assertEqual(len(self.extractor.ignored_hashes), initial_count - 1)
        self.assertNotIn(test_hash, self.extractor.ignored_hashes)

    def test_find_epub_files_empty_directory(self):
        """Test searching for EPUB files in empty directory."""
        result = self.extractor.find_epub_files(self.temp_dir)
        self.assertEqual(result, [])

    def test_custom_ignored_hashes(self):
        """Test initialization with custom hashes."""
        custom_hashes = {"hash1", "hash2", "hash3"}
        extractor = EPUBImageExtractor(ignored_hashes=custom_hashes)

        self.assertEqual(extractor.ignored_hashes, custom_hashes)


class TestMobiImageExtractor(unittest.TestCase):
    """Tests for MobiImageExtractor class."""

    def setUp(self):
        """Initial test setup."""
        self.extractor = MobiImageExtractor()
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        """Cleanup after tests."""
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir)

    def test_initialization(self):
        """Test class initialization."""
        self.assertIsInstance(self.extractor.ignored_hashes, set)
        self.assertTrue(len(self.extractor.ignored_hashes) >= 3)

    def test_hash_bytes_sha256(self):
        """Test SHA256 hash calculation."""
        test_data = b"test data"
        expected_hash = (
            "916f0027a575074ce72a331777c3478d6513f786a591bd892da1a577bf2335f9"
        )
        result = self.extractor.hash_bytes_sha256(test_data)
        self.assertEqual(result, expected_hash)

    def test_add_ignored_hash(self):
        """Test adding hash to ignore list."""
        initial_count = len(self.extractor.ignored_hashes)
        test_hash = "test_hash_mobi_123"
        self.extractor.add_ignored_hash(test_hash)

        self.assertEqual(len(self.extractor.ignored_hashes), initial_count + 1)
        self.assertIn(test_hash, self.extractor.ignored_hashes)

    def test_remove_ignored_hash(self):
        """Test removing hash from ignore list."""
        test_hash = "test_hash_mobi_456"
        self.extractor.add_ignored_hash(test_hash)
        initial_count = len(self.extractor.ignored_hashes)

        self.extractor.remove_ignored_hash(test_hash)

        self.assertEqual(len(self.extractor.ignored_hashes), initial_count - 1)
        self.assertNotIn(test_hash, self.extractor.ignored_hashes)

    def test_find_mobi_files_empty_directory(self):
        """Test searching for MOBI files in empty directory."""
        result = self.extractor.find_mobi_files(self.temp_dir)
        self.assertEqual(result, [])

    def test_custom_ignored_hashes(self):
        """Test initialization with custom hashes."""
        custom_hashes = {"mobi_hash1", "mobi_hash2", "mobi_hash3"}
        extractor = MobiImageExtractor(ignored_hashes=custom_hashes)

        self.assertEqual(extractor.ignored_hashes, custom_hashes)

    def test_is_image_data_jpeg(self):
        """Test JPEG image detection."""
        jpeg_data = b"\xff\xd8\xff\xe0\x00\x10JFIF"
        result = self.extractor._is_image_data(jpeg_data)
        self.assertTrue(result)

    def test_is_image_data_png(self):
        """Test PNG image detection."""
        png_data = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        result = self.extractor._is_image_data(png_data)
        self.assertTrue(result)

    def test_is_image_data_gif(self):
        """Test GIF image detection."""
        gif_data = b"GIF87a\x01\x00\x01\x00"
        result = self.extractor._is_image_data(gif_data)
        self.assertTrue(result)

    def test_is_image_data_bmp(self):
        """Test BMP image detection."""
        bmp_data = b"BM\x36\x00\x00\x00\x00\x00\x00\x00\x36\x00\x00\x00\x28\x00"
        result = self.extractor._is_image_data(bmp_data)
        self.assertTrue(result)

    def test_is_image_data_webp(self):
        """Test WebP image detection."""
        webp_data = b"RIFF\x00\x00\x00\x00WEBPVP8 "
        result = self.extractor._is_image_data(webp_data)
        self.assertTrue(result)

    def test_is_image_data_invalid(self):
        """Test non-image data detection."""
        text_data = b"This is not an image"
        result = self.extractor._is_image_data(text_data)
        self.assertFalse(result)

    def test_is_image_data_too_short(self):
        """Test image detection with insufficient data."""
        short_data = b"abc"
        result = self.extractor._is_image_data(short_data)
        self.assertFalse(result)

    def test_get_image_extension_jpeg(self):
        """Test JPEG extension detection."""
        jpeg_data = b"\xff\xd8\xff\xe0\x00\x10JFIF"
        result = self.extractor._get_image_extension(jpeg_data)
        self.assertEqual(result, ".jpg")

    def test_get_image_extension_png(self):
        """Test PNG extension detection."""
        png_data = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        result = self.extractor._get_image_extension(png_data)
        self.assertEqual(result, ".png")

    def test_get_image_extension_gif(self):
        """Test GIF extension detection."""
        gif_data = b"GIF87a\x01\x00\x01\x00"
        result = self.extractor._get_image_extension(gif_data)
        self.assertEqual(result, ".gif")

    def test_get_image_extension_webp(self):
        """Test WebP extension detection."""
        webp_data = b"RIFF\x00\x00\x00\x00WEBPVP8 "
        result = self.extractor._get_image_extension(webp_data)
        self.assertEqual(result, ".webp")

    def test_get_image_extension_default(self):
        """Test default extension for unknown format."""
        unknown_data = b"unknown image format"
        result = self.extractor._get_image_extension(unknown_data)
        self.assertEqual(result, ".jpg")

    def test_extract_image_order_from_html_mixed_sources(self):
        """Test reading order extraction with mixed MOBI img source formats."""
        html = (
            b'<img src="Images/image0003.jpg" />'
            b'<img src="kindle:embed:0001?mime=image/jpeg" />'
            b'<img recindex="0002" />'
        )
        result = self.extractor._extract_image_order_from_html(html)
        self.assertEqual(result, [3, 1, 2])

    def test_get_image_records_in_order_maps_relative_indices(self):
        """Test relative image references are mapped using first_image_index."""
        jpeg1 = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00"
        jpeg2 = b"\xff\xd8\xff\xe0\x00\x10JFIF\x01"
        jpeg3 = b"\xff\xd8\xff\xe0\x00\x10JFIF\x02"

        chunks = [b"HEAD", b"TEXT", jpeg1, jpeg2, jpeg3]
        offsets = []
        cursor = 0
        for chunk in chunks:
            start = cursor
            end = start + len(chunk)
            offsets.append((start, end))
            cursor = end
        data = b"".join(chunks)

        image_records = self.extractor._get_image_records_in_order(
            data, offsets, [0, 1, 2], first_image_index=2
        )
        self.assertEqual([idx for idx, _ in image_records], [2, 3, 4])

    def test_get_image_records_in_order_fallback_without_html(self):
        """Test fallback to sequential image records when no HTML order is available."""
        jpeg1 = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00"
        jpeg2 = b"\xff\xd8\xff\xe0\x00\x10JFIF\x01"

        chunks = [b"HEAD", jpeg1, b"TEXT", jpeg2]
        offsets = []
        cursor = 0
        for chunk in chunks:
            start = cursor
            end = start + len(chunk)
            offsets.append((start, end))
            cursor = end
        data = b"".join(chunks)

        image_records = self.extractor._get_image_records_in_order(
            data, offsets, html_order=None, first_image_index=1
        )
        self.assertEqual([idx for idx, _ in image_records], [1, 3])

    def test_get_image_records_in_order_infers_relative_one_based(self):
        """Test 1-based relative refs when header first_image_index is missing."""
        jpeg = lambda n: b"\xff\xd8\xff\xe0\x00\x10JFIF" + bytes([n])
        chunks = [b"HEAD", b"TEXT", jpeg(0), jpeg(1), jpeg(2), jpeg(3)]
        offsets = []
        cursor = 0
        for chunk in chunks:
            start = cursor
            end = start + len(chunk)
            offsets.append((start, end))
            cursor = end
        data = b"".join(chunks)

        image_records = self.extractor._get_image_records_in_order(
            data, offsets, html_order=[1, 4, 2], first_image_index=0
        )
        self.assertEqual([idx for idx, _ in image_records], [2, 5, 3, 4])

    def test_read_pdb_records_empty_data(self):
        """Test PDB record reading with empty data."""
        result = self.extractor._read_pdb_records(b"")
        self.assertEqual(result, [])

    def test_read_pdb_records_insufficient_data(self):
        """Test PDB record reading with insufficient data."""
        short_data = b"TPZ" + b"\x00" * 70
        result = self.extractor._read_pdb_records(short_data)
        self.assertEqual(result, [])

    def create_mock_mobi_file(self, filename):
        """Create a mock MOBI file for testing."""
        mock_data = b"TPZ"
        mock_data += b"\x00" * 73
        mock_data += struct.pack(">H", 2)
        mock_data += struct.pack(">L", 100)
        mock_data += b"\x00" * 4
        mock_data += struct.pack(">L", 200)
        mock_data += b"\x00" * 4
        mock_data += b"\x00" * 22
        mock_data += b"MOBI header data" + b"\x00" * 84
        mock_data += (
            b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00\xff\xdb"
        )

        filepath = os.path.join(self.temp_dir, filename)
        with open(filepath, "wb") as f:
            f.write(mock_data)
        return filepath

    def test_find_mobi_files_with_files(self):
        """Test finding MOBI files when they exist."""
        self.create_mock_mobi_file("test1.mobi")
        self.create_mock_mobi_file("test2.azw")
        self.create_mock_mobi_file("test3.azw3")

        with open(os.path.join(self.temp_dir, "test.txt"), "w") as f:
            f.write("not a mobi file")

        result = self.extractor.find_mobi_files(self.temp_dir)

        self.assertEqual(len(result), 3)

        extensions = [os.path.splitext(f)[1] for f in result]
        self.assertIn(".mobi", extensions)
        self.assertIn(".azw", extensions)
        self.assertIn(".azw3", extensions)


class TestExtractorCompatibility(unittest.TestCase):
    """Tests for compatibility between EPUB and MOBI extractors."""

    def setUp(self):
        """Initial test setup."""
        self.epub_extractor = EPUBImageExtractor()
        self.mobi_extractor = MobiImageExtractor()
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        """Cleanup after tests."""
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir)

    def test_same_default_hashes(self):
        """Test that both extractors use the same default ignored hashes."""
        self.assertEqual(
            self.epub_extractor.DEFAULT_IGNORED_HASHES,
            self.mobi_extractor.DEFAULT_IGNORED_HASHES,
        )

    def test_same_hash_function(self):
        """Test that both extractors use the same hash function."""
        test_data = b"compatibility test data"

        epub_hash = self.epub_extractor.hash_bytes_sha256(test_data)
        mobi_hash = self.mobi_extractor.hash_bytes_sha256(test_data)

        self.assertEqual(epub_hash, mobi_hash)

    def test_hash_management_compatibility(self):
        """Test that hash management works the same way."""
        test_hash = "compatibility_test_hash"

        self.epub_extractor.add_ignored_hash(test_hash)
        self.mobi_extractor.add_ignored_hash(test_hash)

        self.assertIn(test_hash, self.epub_extractor.ignored_hashes)
        self.assertIn(test_hash, self.mobi_extractor.ignored_hashes)

        self.epub_extractor.remove_ignored_hash(test_hash)
        self.mobi_extractor.remove_ignored_hash(test_hash)

        self.assertNotIn(test_hash, self.epub_extractor.ignored_hashes)
        self.assertNotIn(test_hash, self.mobi_extractor.ignored_hashes)

    def test_extraction_stats_structure(self):
        """Test that ExtractionStats has all required fields."""
        from src.base_extractor import ExtractionStats
        stats = ExtractionStats()
        stats_dict = stats.to_dict()

        required_keys = {
            "saved",
            "ignored",
            "missing",
            "duplicates",
            "filtered_by_size",
            "filtered_by_dimensions",
            "filtered_by_aspect_ratio",
        }
        self.assertEqual(set(stats_dict.keys()), required_keys)

    def test_image_extensions_compatibility(self):
        """Test that both extractors support compatible image extensions."""
        epub_extensions = self.epub_extractor.IMAGE_EXTENSIONS
        mobi_extensions = self.mobi_extractor.IMAGE_EXTENSIONS

        common_extensions = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}

        for ext in common_extensions:
            self.assertIn(ext, epub_extensions)
            self.assertIn(ext, mobi_extensions)

    def test_image_analysis_metrics_png(self):
        """Test metric parser for PNG dimensions."""
        png_data = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR"
            b"\x00\x00\x01\x00"
            b"\x00\x00\x02\x00"
            b"\x08\x02\x00\x00\x00"
        )
        metrics = parse_image_metrics(png_data)
        self.assertEqual(metrics.width, 256)
        self.assertEqual(metrics.height, 512)
        self.assertEqual(metrics.extension, ".png")

    def test_image_analysis_metrics_webp_lossy(self):
        """Test metric parser for lossy VP8 WebP dimensions."""
        vp8_header = (
            b"RIFF"
            + struct.pack("<I", 22)
            + b"WEBP"
            + b"VP8 "
            + struct.pack("<I", 10)
            + b"\x00\x00\x00"
            + b"\x9d\x01\x2a"
            + struct.pack("<HH", 640, 480)
        )
        metrics = parse_image_metrics(vp8_header)
        self.assertEqual(metrics.width, 640)
        self.assertEqual(metrics.height, 480)
        self.assertEqual(metrics.extension, ".webp")

    def test_image_analysis_metrics_bmp_top_down(self):
        """Test metric parser for top-down BMP with negative height."""
        bmp_data = (
            b"BM"
            + b"\x00" * 16
            + struct.pack("<ii", 320, -240)
            + b"\x00" * 10
        )
        metrics = parse_image_metrics(bmp_data)
        self.assertEqual(metrics.width, 320)
        self.assertEqual(metrics.height, 240)
        self.assertEqual(metrics.extension, ".bmp")

    def test_image_analysis_metrics_jpeg_padded_markers(self):
        """Test metric parser for JPEG with fill bytes and standalone markers."""
        jpeg_data = (
            b"\xff\xd8"
            b"\xff\xff\xd0"
            b"\xff\xff\xc0"
            + struct.pack(">HBHHB", 11, 8, 900, 600, 1)
            + b"\x01\x11\x00"
            + b"\xff\xd9"
        )
        metrics = parse_image_metrics(jpeg_data)
        self.assertEqual(metrics.width, 600)
        self.assertEqual(metrics.height, 900)
        self.assertEqual(metrics.extension, ".jpg")

    def test_image_classification_cover(self):
        """Test image role classification for cover images."""
        png_data = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR"
            b"\x00\x00\x01\x00"
            b"\x00\x00\x02\x00"
            b"\x08\x02\x00\x00\x00"
        )
        metrics = parse_image_metrics(png_data)
        role = classify_image(metrics, is_cover=True)
        self.assertEqual(role, "cover")

    def test_archive_export_cbz_and_cbr(self):
        """Test CBZ and CBR archive creation excludes non-image files."""
        output_dir = os.path.join(self.temp_dir, "book")
        os.makedirs(output_dir, exist_ok=True)
        with open(os.path.join(output_dir, "0000_page.jpg"), "wb") as handle:
            handle.write(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00")
        with open(os.path.join(output_dir, "manifest.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")

        cbz = export_directory_as_comic_archive(output_dir, "cbz")
        cbr = export_directory_as_comic_archive(output_dir, "cbr")

        self.assertTrue(os.path.exists(cbz))
        self.assertTrue(os.path.exists(cbr))

        with zipfile.ZipFile(cbz, "r") as zipf:
            self.assertEqual(zipf.namelist(), ["0000_page.jpg"])

    def test_archive_export_empty_directory_raises(self):
        """Test comic archive export fails when no images exist."""
        empty_dir = os.path.join(self.temp_dir, "empty_book")
        os.makedirs(empty_dir, exist_ok=True)
        with open(os.path.join(empty_dir, "manifest.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")
        with self.assertRaises(ValueError):
            export_directory_as_comic_archive(empty_dir, "cbz")

    def test_pdf_export(self):
        """Test PDF export behavior."""
        output_dir = os.path.join(self.temp_dir, "book_pdf")
        os.makedirs(output_dir, exist_ok=True)
        try:
            from PIL import Image
        except ImportError:
            with open(os.path.join(output_dir, "0000_page.jpg"), "wb") as handle:
                handle.write(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00")
            with self.assertRaises(RuntimeError):
                export_directory_as_pdf(output_dir)
            return

        image = Image.new("RGB", (64, 64), color=(255, 255, 255))
        image.save(os.path.join(output_dir, "0000_page.jpg"), "JPEG")
        image.close()
        pdf_path = export_directory_as_pdf(output_dir)
        self.assertTrue(os.path.exists(pdf_path))

    def test_hash_cache_save_load_and_corrupted_recovery(self):
        """Test HashCache persistence and recovery from malformed JSON."""
        cache_path = os.path.join(self.temp_dir, "nested", "hashes.json")
        cache = HashCache(cache_path)
        self.assertEqual(cache.load(), set())

        cache.add("abc123")
        cache.add("def456")
        self.assertTrue(cache.contains("abc123"))
        cache.save()

        reloaded = HashCache(cache_path)
        self.assertEqual(reloaded.load(), {"abc123", "def456"})

        with open(cache_path, "w", encoding="utf-8") as handle:
            handle.write("{corrupted json")
        recovered = HashCache(cache_path)
        self.assertEqual(recovered.load(), set())

    def test_aspect_ratio_filter_is_symmetric(self):
        """Test max_aspect_ratio rejects both ultra-wide and ultra-tall images."""
        extractor = EPUBImageExtractor(max_aspect_ratio=3.0)
        wide = ImageMetrics(size_bytes=5000, width=1000, height=200, extension=".jpg", mime_type="image/jpeg")
        tall = ImageMetrics(size_bytes=5000, width=200, height=1000, extension=".jpg", mime_type="image/jpeg")
        normal = ImageMetrics(size_bytes=5000, width=600, height=800, extension=".jpg", mime_type="image/jpeg")

        self.assertEqual(extractor.should_skip_image(b"wide", "h1", wide), (True, "extreme_aspect_ratio"))
        self.assertEqual(extractor.should_skip_image(b"tall", "h2", tall), (True, "extreme_aspect_ratio"))
        self.assertEqual(extractor.should_skip_image(b"norm", "h3", normal), (False, ""))

    def test_finalize_writes_standalone_debug_order(self):
        """Test debug_order.json is written when write_debug_order is enabled without manifest."""
        output_dir = os.path.join(self.temp_dir, "debug_only")
        os.makedirs(output_dir, exist_ok=True)
        extractor = EPUBImageExtractor(write_manifest=False, write_debug_order=True)
        payload = {"mode": "epub", "image_references": ["img1.jpg"]}

        extractor.finalize_book_output(output_dir, manifest=None, debug_order=payload)

        debug_path = os.path.join(output_dir, "debug_order.json")
        self.assertTrue(os.path.exists(debug_path))
        self.assertFalse(os.path.exists(os.path.join(output_dir, "manifest.json")))
        with open(debug_path, "r", encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), payload)
        self.assertEqual(extractor.get_last_debug_order(), payload)

    def test_resolve_output_dir_preserves_subdirectories(self):
        """Test recursive output resolution avoids colliding folders with identical filenames."""
        extractor = EPUBImageExtractor()
        root = os.path.join(self.temp_dir, "library")
        file_a = os.path.join(root, "series_a", "vol1.epub")
        file_b = os.path.join(root, "series_b", "vol1.epub")

        out_a = extractor._resolve_output_dir(root, file_a)
        out_b = extractor._resolve_output_dir(root, file_b)
        self.assertNotEqual(out_a, out_b)
        self.assertEqual(out_a, os.path.join(root, "series_a", "vol1"))

        custom_base = os.path.join(self.temp_dir, "exports")
        custom_a = extractor._resolve_output_dir(root, file_a, output_base_dir=custom_base)
        self.assertEqual(custom_a, os.path.join(custom_base, "series_a", "vol1"))

    def _make_png(self, width: int, height: int, payload: bytes) -> bytes:
        """Build a minimal PNG byte sequence with custom dimensions and trailing payload."""
        return (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR"
            + struct.pack(">II", width, height)
            + b"\x08\x02\x00\x00\x00"
            + payload
        )

    def _create_sample_epub(self, filename: str) -> str:
        """Create a synthetic EPUB with OPF spine, cover meta, SVG image, encoded path, and duplicate."""
        epub_path = os.path.join(self.temp_dir, filename)
        cover_bytes = self._make_png(400, 600, b"C" * 5000)
        page1_bytes = self._make_png(500, 700, b"1" * 5000)
        page2_bytes = self._make_png(500, 700, b"2" * 5000)

        container_xml = (
            '<?xml version="1.0"?>'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>'
        )
        content_opf = (
            '<?xml version="1.0"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>Sample Manga</dc:title>"
            "<dc:creator>Test Author</dc:creator>"
            '<meta name="cover" content="img-hero"/>'
            "</metadata>"
            "<manifest>"
            '<item id="ch2" href="Text/ch2.htm" media-type="application/xhtml+xml"/>'
            '<item id="ch1" href="Text/ch1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="img-hero" href="Images/hero%20art.png" media-type="image/png"/>'
            "</manifest>"
            "<spine>"
            '<itemref idref="ch1"/>'
            '<itemref idref="ch2"/>'
            "</spine>"
            "</package>"
        )
        ch1_xhtml = (
            "<html><body>"
            '<svg><image xlink:href="../Images/hero%20art.png?v=1"/></svg>'
            '<img src="../Images/page%201.png#top"/>'
            '<img src="https://example.com/external.png"/>'
            "</body></html>"
        )
        ch2_htm = (
            "<html><body>"
            '<img src="../Images/page%202.png"/>'
            '<img src="../Images/dup_page1.png"/>'
            '<img src="../Images/missing.png"/>'
            "</body></html>"
        )

        with zipfile.ZipFile(epub_path, "w") as zipf:
            zipf.writestr("META-INF/container.xml", container_xml)
            zipf.writestr("OEBPS/content.opf", content_opf)
            zipf.writestr("OEBPS/Text/ch1.xhtml", ch1_xhtml)
            zipf.writestr("OEBPS/Text/ch2.htm", ch2_htm)
            zipf.writestr("OEBPS/Images/hero art.png", cover_bytes)
            zipf.writestr("OEBPS/Images/page 1.png", page1_bytes)
            zipf.writestr("OEBPS/Images/page 2.png", page2_bytes)
            zipf.writestr("OEBPS/Images/dup_page1.png", page1_bytes)

        return epub_path

    def test_epub_normalize_path_decodes_uri_and_strips_query(self):
        """Test normalize_path decodes percent encoding and strips query and fragment."""
        result = self.epub_extractor.normalize_path(
            "OEBPS/Text/ch1.xhtml", "../Images/page%201.png?v=2#frag"
        )
        self.assertEqual(result, "OEBPS/Images/page 1.png")

    def test_epub_extract_order_svg_cover_and_dry_run_dedup(self):
        """Test EPUB extraction handles SVG refs, OPF cover meta, dedup, and dry runs."""
        epub_path = self._create_sample_epub("sample.epub")
        out_dir = os.path.join(self.temp_dir, "sample_out")

        metadata = self.epub_extractor.extract_metadata(epub_path)
        self.assertEqual(metadata.title, "Sample Manga")
        self.assertEqual(metadata.author, "Test Author")
        self.assertIsNotNone(metadata.cover_image)

        self.epub_extractor.reset_extraction_state()
        dry_stats = self.epub_extractor.extract_images(epub_path, out_dir, dry_run=True)
        self.assertEqual(dry_stats.saved, 3)
        self.assertEqual(dry_stats.duplicates, 1)
        self.assertEqual(dry_stats.missing, 1)
        self.assertFalse(os.path.exists(out_dir))
        self.assertIsNotNone(self.epub_extractor.get_last_debug_order())

        self.epub_extractor.reset_extraction_state()
        real_stats = self.epub_extractor.extract_images(epub_path, out_dir, dry_run=False)
        self.assertEqual(real_stats.saved, 3)
        self.assertEqual(real_stats.duplicates, 1)
        self.assertEqual(real_stats.missing, 1)
        self.assertEqual(
            sorted(os.listdir(out_dir)),
            ["0000_cover.png", "0001_page.png", "0002_page.png"],
        )

    def test_epub_extract_from_directory_persists_hash_cache_in_parallel(self):
        """Test EPUB directory extraction uses BaseExtractor parallelism and saves hash cache."""
        self._create_sample_epub("book_a.epub")
        cache_path = os.path.join(self.temp_dir, "cache", "hashes.json")
        output_base = os.path.join(self.temp_dir, "exports")
        extractor = EPUBImageExtractor(
            hash_cache_path=cache_path,
            parallelism=2,
            show_progress=False,
        )
        results = extractor.extract_from_directory(
            self.temp_dir, output_base_dir=output_base
        )
        self.assertEqual(len(results), 1)
        self.assertTrue(os.path.exists(cache_path))
        self.assertTrue(os.path.isdir(os.path.join(output_base, "book_a")))

    def _build_synthetic_mobi(
        self,
        filename: str,
        encryption_type: int = 0,
        header_length: int = 232,
        first_image_index: int = 2,
        include_exth_cover: bool = True,
        duplicate_second_image: bool = False,
    ) -> str:
        """Build a valid minimal MOBI file with PalmDB, PalmDOC, MOBI, EXTH, HTML, and PNG records."""
        cover_png = self._make_png(400, 600, b"M" * 5000)
        page_png = self._make_png(500, 700, b"P" * 5000)
        html_bytes = b'<html><body><img recindex="1"/><img recindex="2"/></body></html>'

        palmdoc = struct.pack(
            ">HHIHHH2s",
            1,
            0,
            len(html_bytes),
            1,
            4096,
            encryption_type,
            b"\x00\x00",
        )
        mobi_header = bytearray(header_length)
        mobi_header[0:4] = b"MOBI"
        struct.pack_into(">L", mobi_header, 4, header_length)
        struct.pack_into(">L", mobi_header, 108, first_image_index)
        if include_exth_cover and header_length >= 132:
            struct.pack_into(">L", mobi_header, 128, 0x40)

        exth = bytearray()
        if include_exth_cover:
            title_val = b"Synthetic MOBI"
            title_rec = struct.pack(">LL", 503, 8 + len(title_val)) + title_val
            cover_rec = struct.pack(">LLL", 201, 12, 0)
            exth_body = title_rec + cover_rec
            exth.extend(b"EXTH")
            exth.extend(struct.pack(">LL", 12 + len(exth_body), 2))
            exth.extend(exth_body)

        record0 = bytes(palmdoc) + bytes(mobi_header) + bytes(exth)
        second_img = cover_png if duplicate_second_image else page_png
        records_data = [record0, html_bytes, cover_png, second_img]

        pdb_header = bytearray(78)
        pdb_header[0:8] = b"TESTMOBI"
        pdb_header[60:68] = b"BOOKMOBI"
        struct.pack_into(">H", pdb_header, 76, len(records_data))

        table_size = len(records_data) * 8
        cursor = 78 + table_size
        record_table = bytearray()
        for idx, rec in enumerate(records_data):
            record_table.extend(struct.pack(">LL", cursor, idx))
            cursor += len(rec)

        full_data = bytes(pdb_header) + bytes(record_table) + b"".join(records_data)
        filepath = os.path.join(self.temp_dir, filename)
        with open(filepath, "wb") as handle:
            handle.write(full_data)
        return filepath

    def test_mobi_rejects_drm_encrypted_file(self):
        """Test MOBI extraction raises InvalidFileError for DRM-encrypted files."""
        mobi_path = self._build_synthetic_mobi("drm.mobi", encryption_type=2)
        out_dir = os.path.join(self.temp_dir, "drm_out")
        with self.assertRaises(InvalidFileError):
            self.mobi_extractor.extract_images(mobi_path, out_dir)

    def test_mobi_parses_232_header_exth_cover_and_dry_run_dedup(self):
        """Test MOBI parses EXTH from 232-byte header, classifies cover, and deduplicates in dry run."""
        mobi_path = self._build_synthetic_mobi(
            "cover_dedup.mobi",
            header_length=232,
            first_image_index=2,
            include_exth_cover=True,
            duplicate_second_image=True,
        )
        out_dir = os.path.join(self.temp_dir, "cover_dedup_out")

        metadata = self.mobi_extractor.extract_metadata(mobi_path)
        self.assertEqual(metadata.title, "Synthetic MOBI")
        self.assertIsNotNone(metadata.cover_image)

        self.mobi_extractor.reset_extraction_state()
        dry_stats = self.mobi_extractor.extract_images(mobi_path, out_dir, dry_run=True)
        self.assertEqual(dry_stats.saved, 1)
        self.assertEqual(dry_stats.duplicates, 1)
        self.assertIsNotNone(self.mobi_extractor.get_last_debug_order())

        self.mobi_extractor.reset_extraction_state()
        real_stats = self.mobi_extractor.extract_images(mobi_path, out_dir, dry_run=False)
        self.assertEqual(real_stats.saved, 1)
        self.assertEqual(real_stats.duplicates, 1)
        self.assertEqual(os.listdir(out_dir), ["0000_cover.png"])

    def test_mobi_handles_sentinel_first_image_index_and_zero_distance_palmdoc(self):
        """Test MOBI ignores 0xFFFFFFFF first_image_index sentinel and guards zero-distance LZ77."""
        mobi_path = self._build_synthetic_mobi(
            "sentinel.mobi",
            first_image_index=0xFFFFFFFF,
            include_exth_cover=False,
        )
        out_dir = os.path.join(self.temp_dir, "sentinel_out")
        self.mobi_extractor.reset_extraction_state()
        stats = self.mobi_extractor.extract_images(mobi_path, out_dir)
        self.assertEqual(stats.saved, 2)

        decompressed = self.mobi_extractor._decompress_palmdoc(b"A\x80\x00B")
        self.assertEqual(decompressed, b"AB")

    def test_cli_legacy_extract_output_dir_inspect_and_verify(self):
        """Test CLI legacy fallback, --output-dir, inspect --debug-order, and verify."""
        epub_path = self._create_sample_epub("cli_book.epub")
        output_base = os.path.join(self.temp_dir, "cli_exports")

        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main.run_cli([self.temp_dir, "--output-dir", output_base])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isdir(os.path.join(output_base, "cli_book")))

        inspect_buf = io.StringIO()
        with redirect_stdout(inspect_buf):
            inspect_code = cli_main.run_cli(["inspect", epub_path, "--debug-order"])
        self.assertEqual(inspect_code, 0)
        self.assertIn("Debug order:", inspect_buf.getvalue())
        self.assertIn("OEBPS/Images/hero art.png", inspect_buf.getvalue())

        verify_buf = io.StringIO()
        with redirect_stdout(verify_buf):
            verify_code = cli_main.run_cli(["verify", self.temp_dir, "--format", "epub"])
        self.assertEqual(verify_code, 0)
        self.assertIn("Verification passed.", verify_buf.getvalue())

    def test_cli_rejects_negative_filter_values(self):
        """Test CLI argument validation rejects negative sizes and non-positive parallelism."""
        parser = cli_main.build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["extract", ".", "--min-size", "-1"])
        with self.assertRaises(SystemExit):
            parser.parse_args(["extract", ".", "--parallelism", "0"])


if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    suite.addTests(loader.loadTestsFromTestCase(TestEPUBImageExtractor))
    suite.addTests(loader.loadTestsFromTestCase(TestMobiImageExtractor))
    suite.addTests(loader.loadTestsFromTestCase(TestExtractorCompatibility))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    exit(0 if result.wasSuccessful() else 1)
