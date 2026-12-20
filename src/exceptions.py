"""Custom exceptions for eBook Image Extractor."""

from typing import Optional


class EbookExtractorError(Exception):
    """Base exception for all ebook extractor errors."""


class InvalidFileError(EbookExtractorError):
    """Raised when a file is not a valid ebook format."""

    def __init__(
        self,
        filepath: str,
        expected_format: str,
        message: Optional[str] = None,
    ):
        """Initialize an invalid file error.

        :param filepath: Path to the invalid file.
        :param expected_format: Expected ebook format name.
        :param message: Optional custom error message.
        """
        self.filepath = filepath
        self.expected_format = expected_format
        self.message = message or f"'{filepath}' is not a valid {expected_format} file"
        super().__init__(self.message)


class ExtractionError(EbookExtractorError):
    """Raised when image extraction fails."""

    def __init__(self, filepath: str, reason: str):
        """Initialize an extraction error.

        :param filepath: Path to the ebook being processed.
        :param reason: Description of the failure.
        """
        self.filepath = filepath
        self.reason = reason
        self.message = f"Failed to extract images from '{filepath}': {reason}"
        super().__init__(self.message)


class CorruptedFileError(EbookExtractorError):
    """Raised when an ebook file appears to be corrupted."""

    def __init__(self, filepath: str, details: Optional[str] = None):
        """Initialize a corrupted file error.

        :param filepath: Path to the corrupted file.
        :param details: Optional corruption details.
        """
        self.filepath = filepath
        self.details = details
        self.message = f"File '{filepath}' appears to be corrupted"
        if details:
            self.message += f": {details}"
        super().__init__(self.message)


class NoImagesFoundError(EbookExtractorError):
    """Raised when no images are found in the ebook."""

    def __init__(self, filepath: str):
        """Initialize a no-images-found error.

        :param filepath: Path to the ebook without images.
        """
        self.filepath = filepath
        self.message = f"No images found in '{filepath}'"
        super().__init__(self.message)


class OutputDirectoryError(EbookExtractorError):
    """Raised when there is an issue preparing the output directory."""

    def __init__(self, directory: str, reason: str):
        """Initialize an output directory error.

        :param directory: Output directory path.
        :param reason: Reason the directory operation failed.
        """
        self.directory = directory
        self.reason = reason
        self.message = f"Output directory error '{directory}': {reason}"
        super().__init__(self.message)
