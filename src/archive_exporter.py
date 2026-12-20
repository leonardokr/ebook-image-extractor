"""Archive exporters for extracted image directories."""

import os
import zipfile


SUPPORTED_ARCHIVE_IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".gif",
    ".bmp",
    ".svg",
}


def export_directory_as_comic_archive(output_dir: str, archive_format: str) -> str:
    """Export image files in a directory into a ZIP-based CBZ or CBR archive.

    :param output_dir: Source directory with extracted images.
    :param archive_format: ``cbz`` or ``cbr``.
    :return: Archive file path.
    :raises ValueError: When archive format is unsupported or no images exist.
    """
    normalized = archive_format.lower()
    if normalized not in {"cbz", "cbr"}:
        raise ValueError(f"Unsupported archive format: {archive_format}")

    image_files = []
    for name in sorted(os.listdir(output_dir)):
        file_path = os.path.join(output_dir, name)
        ext = os.path.splitext(name)[1].lower()
        if os.path.isfile(file_path) and ext in SUPPORTED_ARCHIVE_IMAGE_EXTENSIONS:
            image_files.append((name, file_path))

    if not image_files:
        raise ValueError("No supported images available for comic archive export.")

    archive_path = f"{output_dir}.{normalized}"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zipf:
        for name, file_path in image_files:
            zipf.write(file_path, arcname=name)
    return archive_path
