"""Exception hierarchy.

Every exception carries a user-facing message in Polish (``str(exc)``) and an
optional ``hint`` explaining how to fix the problem. The UI and the CLI show
both, so messages must be understandable without reading a traceback.
"""

from __future__ import annotations


class HandwritingError(Exception):
    """Base class for all expected (user-facing) errors of the application."""

    def __init__(self, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def describe(self) -> str:
        """Return the message together with the hint (if any)."""
        if self.hint:
            return f"{self.message}\nWskazówka: {self.hint}"
        return self.message


class ConfigError(HandwritingError):
    """Invalid or unreadable configuration."""


class ProfileError(HandwritingError):
    """Problem with a handwriting profile (duplicate name, invalid id...)."""


class ProfileNotFoundError(ProfileError):
    """Requested profile does not exist."""


class DataImportError(HandwritingError):
    """File could not be imported (unsupported format, corrupted file...)."""


class PreprocessingError(HandwritingError):
    """Image preprocessing failed."""


class SegmentationError(HandwritingError):
    """Line/word segmentation failed."""


class TranscriptionError(HandwritingError):
    """Automatic transcription (Claude API) failed.

    ``fatal`` errors (missing key, no credit...) would repeat for every line,
    so a batch stops at the first one instead of sending the remaining images.
    """

    def __init__(self, message: str, hint: str | None = None, fatal: bool = False) -> None:
        super().__init__(message, hint)
        self.fatal = fatal


class SampleNotFoundError(HandwritingError):
    """Requested sample/page/glyph does not exist."""


class DatasetValidationError(HandwritingError):
    """Data is empty or invalid for the requested operation."""

    def __init__(self, message: str, problems: list[str] | None = None, hint: str | None = None) -> None:
        super().__init__(message, hint)
        self.problems = problems or []

    def describe(self) -> str:
        text = super().describe()
        if self.problems:
            text += "\n" + "\n".join(f"- {p}" for p in self.problems)
        return text


class ModelError(HandwritingError):
    """Generation backend error."""


class ModelNotLoadedError(ModelError):
    """Operation requires a loaded model."""


class DependencyMissingError(ModelError):
    """Optional Python dependency (e.g. pytesseract) is not installed."""


class GenerationError(HandwritingError):
    """Text/page generation failed."""


class LatexParseError(HandwritingError):
    """LaTeX input is outside the supported subset or malformed."""

    def __init__(self, message: str, position: int | None = None, hint: str | None = None) -> None:
        super().__init__(message, hint)
        self.position = position


class ExportError(HandwritingError):
    """PNG/PDF export failed."""
