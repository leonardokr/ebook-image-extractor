#!/usr/bin/env python3
"""Command-line interface for eBook image extraction."""

import argparse
import json
import logging
import os
import sys
import traceback
from typing import Dict, List, Optional, Tuple

from src import __version__
from src.epub_extractor import EPUBImageExtractor
from src.logging_utils import configure_json_logger
from src.mobi_extractor import MobiImageExtractor


KNOWN_TOP_LEVEL_TOKENS = {
    "extract",
    "scan",
    "inspect",
    "verify",
    "-h",
    "--help",
    "--version",
}


def _non_negative_int(value: str) -> int:
    """Parse an integer argument requiring a value greater than or equal to zero.

    :param value: Raw CLI string argument.
    :return: Parsed integer.
    :raises argparse.ArgumentTypeError: When the value is negative or not an integer.
    """
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid integer value: {value}") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("Value must be greater than or equal to 0.")
    return parsed


def _positive_int(value: str) -> int:
    """Parse an integer argument requiring a value greater than or equal to one.

    :param value: Raw CLI string argument.
    :return: Parsed integer.
    :raises argparse.ArgumentTypeError: When the value is less than one or not an integer.
    """
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid integer value: {value}") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("Value must be greater than or equal to 1.")
    return parsed


def _non_negative_float(value: str) -> float:
    """Parse a float argument requiring a value greater than or equal to zero.

    :param value: Raw CLI string argument.
    :return: Parsed float.
    :raises argparse.ArgumentTypeError: When the value is negative or not a float.
    """
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid float value: {value}") from exc
    if parsed < 0.0:
        raise argparse.ArgumentTypeError("Value must be greater than or equal to 0.")
    return parsed


def _normalize_argv(raw_args: List[str]) -> List[str]:
    """Prepend the default extract subcommand when legacy arguments are supplied.

    :param raw_args: Command-line arguments excluding the program name.
    :return: Normalized argument list suitable for subparser parsing.
    """
    if not raw_args:
        return ["extract"]
    if raw_args[0] in KNOWN_TOP_LEVEL_TOKENS:
        return raw_args
    return ["extract"] + raw_args


def _configure_extractor_logging(extractor, json_logs: bool) -> None:
    """Configure extractor logging.

    :param extractor: Extractor instance.
    :param json_logs: JSON logs flag.
    """
    if json_logs:
        configure_json_logger(extractor.logger)


def _build_common_extractor_kwargs(args: argparse.Namespace) -> Dict:
    """Build shared constructor kwargs.

    :param args: Parsed arguments.
    :return: Constructor options.
    """
    return {
        "min_image_size": args.min_size,
        "min_width": args.min_width,
        "min_height": args.min_height,
        "max_aspect_ratio": args.max_aspect_ratio,
        "enable_deduplication": not args.no_dedup,
        "write_manifest": args.manifest,
        "write_debug_order": args.debug_order,
        "archive_format": args.archive_format,
        "hash_cache_path": args.hash_cache,
        "parallelism": args.parallelism,
    }


def _make_extractors(
    args: argparse.Namespace,
) -> Tuple[Optional[EPUBImageExtractor], Optional[MobiImageExtractor]]:
    """Create requested extractors.

    :param args: Parsed arguments.
    :return: Tuple with EPUB and MOBI extractors.
    """
    kwargs = _build_common_extractor_kwargs(args)
    epub = None
    mobi = None
    if args.format in {"epub", "auto"}:
        epub = EPUBImageExtractor(**kwargs)
    if args.format in {"mobi", "auto"}:
        mobi = MobiImageExtractor(**kwargs)
    log_level = logging.DEBUG if args.verbose else logging.INFO
    for extractor in [epub, mobi]:
        if extractor:
            extractor.set_log_level(log_level)
            _configure_extractor_logging(extractor, args.json_logs)
            if args.ignore_hashes:
                for hash_value in args.ignore_hashes:
                    extractor.add_ignored_hash(hash_value)
    return epub, mobi


def _collect_files(
    epub: Optional[EPUBImageExtractor],
    mobi: Optional[MobiImageExtractor],
    directory: str,
    recursive: bool,
) -> Tuple[List[str], List[str]]:
    """Collect files by format.

    :param epub: EPUB extractor.
    :param mobi: MOBI extractor.
    :param directory: Search directory.
    :param recursive: Recursive flag.
    :return: Tuple of EPUB and MOBI files.
    """
    epub_files = epub.find_files(directory, recursive) if epub else []
    mobi_files = mobi.find_files(directory, recursive) if mobi else []
    return epub_files, mobi_files


def _print_metadata(label: str, metadata) -> None:
    """Render metadata block.

    :param label: File label.
    :param metadata: Metadata object.
    """
    print(label)
    if metadata.title:
        print(f"  Title: {metadata.title}")
    if metadata.author:
        print(f"  Author: {metadata.author}")
    if metadata.publisher:
        print(f"  Publisher: {metadata.publisher}")
    if metadata.language:
        print(f"  Language: {metadata.language}")


def run_scan(args: argparse.Namespace) -> int:
    """Execute scan command.

    :param args: Parsed arguments.
    :return: Exit code.
    """
    epub, mobi = _make_extractors(args)
    epub_files, mobi_files = _collect_files(epub, mobi, args.directory, args.recursive)
    total = len(epub_files) + len(mobi_files)
    if total == 0:
        print("No supported files found.")
        return 0
    print(f"Found {total} ebook file(s).")
    for path in epub_files:
        print(f"EPUB: {path}")
    for path in mobi_files:
        print(f"MOBI: {path}")
    return 0


def run_inspect(args: argparse.Namespace) -> int:
    """Execute inspect command.

    :param args: Parsed arguments.
    :return: Exit code.
    """
    if not os.path.isfile(args.file):
        print(f"Error: file not found: {args.file}")
        return 1
    lower = args.file.lower()
    if lower.endswith(".epub"):
        extractor = EPUBImageExtractor(write_debug_order=args.debug_order)
    elif lower.endswith((".mobi", ".azw", ".azw3")):
        extractor = MobiImageExtractor(write_debug_order=args.debug_order)
    else:
        print("Unsupported file extension.")
        return 1
    extractor.set_log_level(logging.DEBUG if args.verbose else logging.INFO)
    _configure_extractor_logging(extractor, args.json_logs)
    metadata = extractor.extract_metadata(args.file)
    _print_metadata(f"\n{os.path.basename(args.file)}:", metadata)
    extractor.reset_extraction_state()
    stats = extractor.extract_images(
        args.file, os.path.join(args.temp_dir, "_inspect"), dry_run=True
    )
    print("\nDry-run summary:")
    print(json.dumps(stats.to_dict(), indent=2))
    if args.debug_order:
        print("\nDebug order:")
        print(json.dumps(extractor.get_last_debug_order() or {}, indent=2))
    return 0


def run_verify(args: argparse.Namespace) -> int:
    """Execute verify command.

    :param args: Parsed arguments.
    :return: Exit code.
    """
    epub, mobi = _make_extractors(args)
    epub_files, mobi_files = _collect_files(epub, mobi, args.directory, args.recursive)
    failures: List[Tuple[str, str]] = []
    if epub:
        for path in epub_files:
            try:
                epub.reset_extraction_state()
                stats = epub.extract_images(
                    path,
                    os.path.join(args.directory, "_verify"),
                    dry_run=True,
                    use_html_refs=not args.all_images,
                )
                if stats.saved == 0:
                    failures.append((path, "no extractable images found"))
            except Exception as exc:
                failures.append((path, str(exc)))
    if mobi:
        for path in mobi_files:
            try:
                mobi.reset_extraction_state()
                stats = mobi.extract_images(
                    path,
                    os.path.join(args.directory, "_verify"),
                    dry_run=True,
                )
                if stats.saved == 0:
                    failures.append((path, "no extractable images found"))
            except Exception as exc:
                failures.append((path, str(exc)))
    if failures:
        print("Verification failed for:")
        for path, reason in failures:
            print(f"{path}: {reason}")
        return 1
    print("Verification passed.")
    return 0


def run_extract(args: argparse.Namespace) -> int:
    """Execute extract command.

    :param args: Parsed arguments.
    :return: Exit code.
    """
    epub, mobi = _make_extractors(args)
    epub_files, mobi_files = _collect_files(epub, mobi, args.directory, args.recursive)
    if not epub_files and not mobi_files:
        print(
            "No supported eBook files (EPUB, MOBI, AZW) found in the specified directory."
        )
        return 0

    if args.show_metadata:
        print("\n=== BOOK METADATA ===")
        for path in epub_files:
            _print_metadata(f"\n{os.path.basename(path)}:", epub.extract_metadata(path))
        for path in mobi_files:
            _print_metadata(f"\n{os.path.basename(path)}:", mobi.extract_metadata(path))
        print()

    if epub_files and epub:
        print("=== PROCESSING EPUB FILES ===")
        epub.extract_from_directory(
            args.directory,
            use_html_refs=not args.all_images,
            recursive=args.recursive,
            dry_run=args.dry_run,
            output_base_dir=args.output_dir,
        )

    if mobi_files and mobi:
        if epub_files:
            print("\n" + "=" * 50)
        print("=== PROCESSING MOBI FILES ===")
        mobi.extract_from_directory(
            args.directory,
            recursive=args.recursive,
            dry_run=args.dry_run,
            output_base_dir=args.output_dir,
        )
    return 0


def _add_common_flags(parser: argparse.ArgumentParser) -> None:
    """Add common extractor options.

    :param parser: Parser object.
    """
    parser.add_argument("--format", choices=["epub", "mobi", "auto"], default="auto")
    parser.add_argument("--recursive", "-r", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--all-images", action="store_true")
    parser.add_argument("--show-metadata", action="store_true")
    parser.add_argument("--add-ignore-hash", action="append", dest="ignore_hashes")
    parser.add_argument("--min-size", type=_non_negative_int, default=0)
    parser.add_argument("--min-width", type=_non_negative_int, default=0)
    parser.add_argument("--min-height", type=_non_negative_int, default=0)
    parser.add_argument("--max-aspect-ratio", type=_non_negative_float, default=0.0)
    parser.add_argument("--no-dedup", action="store_true")
    parser.add_argument("--manifest", action="store_true")
    parser.add_argument("--debug-order", action="store_true")
    parser.add_argument("--archive-format", choices=["cbz", "cbr", "pdf"])
    parser.add_argument("--hash-cache")
    parser.add_argument("--parallelism", type=_positive_int, default=1)
    parser.add_argument("--json-logs", action="store_true")
    parser.add_argument("--verbose", "-v", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    """Construct the top-level CLI argument parser with all subcommands.

    :return: Configured :class:`argparse.ArgumentParser`.
    """
    parser = argparse.ArgumentParser(
        description="Extract images from EPUB and MOBI files"
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")

    extract_parser = subparsers.add_parser("extract")
    extract_parser.add_argument("directory", nargs="?", default=".")
    extract_parser.add_argument("--output-dir", "-o", default=None)
    _add_common_flags(extract_parser)

    scan_parser = subparsers.add_parser("scan")
    scan_parser.add_argument("directory", nargs="?", default=".")
    scan_parser.add_argument(
        "--format", choices=["epub", "mobi", "auto"], default="auto"
    )
    scan_parser.add_argument("--recursive", "-r", action="store_true")
    scan_parser.add_argument("--verbose", "-v", action="store_true")
    scan_parser.add_argument("--json-logs", action="store_true")
    scan_parser.add_argument("--add-ignore-hash", action="append", dest="ignore_hashes")
    scan_parser.set_defaults(
        ignore_hashes=None,
        min_size=0,
        min_width=0,
        min_height=0,
        max_aspect_ratio=0.0,
        no_dedup=False,
        manifest=False,
        debug_order=False,
        archive_format=None,
        hash_cache=None,
        parallelism=1,
        dry_run=True,
        all_images=False,
        show_metadata=False,
        output_dir=None,
    )

    inspect_parser = subparsers.add_parser("inspect")
    inspect_parser.add_argument("file")
    inspect_parser.add_argument("--temp-dir", default=".")
    inspect_parser.add_argument("--debug-order", action="store_true")
    inspect_parser.add_argument("--json-logs", action="store_true")
    inspect_parser.add_argument("--verbose", "-v", action="store_true")

    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("directory", nargs="?", default=".")
    _add_common_flags(verify_parser)

    return parser


def run_cli(argv: Optional[List[str]] = None) -> int:
    """Parse arguments and execute the selected CLI command.

    :param argv: Optional argument list excluding the program name.
    :return: Process exit code.
    """
    raw_args = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(_normalize_argv(raw_args))

    if getattr(args, "directory", None) and not os.path.isdir(args.directory):
        print(f"Error: directory '{args.directory}' not found.")
        return 1

    try:
        if args.command == "scan":
            return run_scan(args)
        if args.command == "inspect":
            return run_inspect(args)
        if args.command == "verify":
            return run_verify(args)
        return run_extract(args)
    except KeyboardInterrupt:
        print("\nOperation canceled by user.")
        return 1
    except Exception as exc:
        print(f"Error: {exc}")
        if getattr(args, "verbose", False):
            traceback.print_exc()
        return 1


def main() -> None:
    """CLI entry point."""
    sys.exit(run_cli())


if __name__ == "__main__":
    main()
