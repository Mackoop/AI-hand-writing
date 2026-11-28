"""PNG export of generated pages."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence
from pathlib import Path

from PIL import Image

from handwriting.core.errors import ExportError


def _png_bytes(image: Image.Image, dpi: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", dpi=(dpi, dpi), optimize=True)
    return buffer.getvalue()


def export_page_png(image: Image.Image, path: str | Path, dpi: int) -> Path:
    """Save one page as PNG with DPI metadata (important for correct print size)."""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_png_bytes(image, dpi))
    except OSError as exc:
        raise ExportError(f"Nie udało się zapisać PNG {path}: {exc}") from exc
    return path


def export_pages_png(images: Sequence[Image.Image], directory: str | Path, dpi: int,
                     stem: str = "strona") -> list[Path]:
    """Save all pages as ``<stem>_001.png``, ``<stem>_002.png``…"""
    if not images:
        raise ExportError("Brak stron do eksportu.")
    directory = Path(directory)
    return [export_page_png(img, directory / f"{stem}_{i + 1:03d}.png", dpi) for i, img in enumerate(images)]


def page_png_bytes(image: Image.Image, dpi: int) -> bytes:
    """PNG bytes of a page (Streamlit download button)."""
    return _png_bytes(image, dpi)


def pages_zip_bytes(images: Sequence[Image.Image], dpi: int, stem: str = "strona") -> bytes:
    """ZIP archive with all pages as PNG files."""
    if not images:
        raise ExportError("Brak stron do eksportu.")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for i, img in enumerate(images):
            archive.writestr(f"{stem}_{i + 1:03d}.png", _png_bytes(img, dpi))
    return buffer.getvalue()
