"""Import of scans (PNG, JPG/JPEG, multi-page PDF, folders).

Original files are copied unchanged into ``data/profiles/<id>/raw`` and are
never modified or deleted by processing. PDF pages are rendered to PNG at the
configured DPI; every page gets a row in the ``pages`` table.
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from handwriting.core.config import ImportSettings
from handwriting.core.errors import DataImportError
from handwriting.data.repository import DataRepository, Page, SourceFile
from handwriting.utils.fs import new_id, sha256_file
from handwriting.utils.images import load_image

log = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".png": "png", ".jpg": "jpg", ".jpeg": "jpg", ".pdf": "pdf"}
_MAGIC = {"png": (b"\x89PNG\r\n\x1a\n",), "jpg": (b"\xff\xd8\xff",), "pdf": (b"%PDF",)}


@dataclass
class ImportResult:
    """Outcome of importing one file."""

    path: Path
    source: SourceFile | None = None
    pages: list[Page] = field(default_factory=list)
    skipped: bool = False
    message: str = ""


def collect_inputs(inputs: list[str | Path], recursive: bool = True) -> list[Path]:
    """Expand files and folders into a sorted list of supported files.

    Raises:
        DataImportError: a given path does not exist.
    """
    files: list[Path] = []
    for item in inputs:
        path = Path(item)
        if not path.exists():
            raise DataImportError(f"Ścieżka nie istnieje: {path}")
        if path.is_dir():
            pattern = "**/*" if recursive else "*"
            files.extend(p for p in sorted(path.glob(pattern)) if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS)
        else:
            files.append(path)
    seen: dict[Path, None] = {}
    for f in files:
        seen.setdefault(f.resolve(), None)
    return list(seen)


def validate_file(path: Path, max_size_mb: int = 300) -> str:
    """Check extension, size, magic bytes and readability. Returns the file type."""
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise DataImportError(f"Nieobsługiwany format pliku: {path.name}",
                              hint="Obsługiwane formaty: PNG, JPG, JPEG, PDF.")
    if not path.is_file():
        raise DataImportError(f"To nie jest plik: {path}")
    size_mb = path.stat().st_size / 1024**2
    if size_mb == 0:
        raise DataImportError(f"Plik jest pusty: {path.name}")
    if size_mb > max_size_mb:
        raise DataImportError(f"Plik {path.name} ma {size_mb:.0f} MB (limit {max_size_mb} MB).",
                              hint="Zwiększ import.max_file_size_mb w configs/data.yaml.")
    file_type = SUPPORTED_EXTENSIONS[ext]
    with open(path, "rb") as handle:
        head = handle.read(16)
    if not any(head.startswith(m) for m in _MAGIC[file_type]):
        raise DataImportError(f"Zawartość pliku {path.name} nie odpowiada rozszerzeniu {ext} (plik uszkodzony?).")
    if file_type == "pdf":
        _open_pdf(path).close()
    else:
        try:
            with Image.open(path) as img:
                img.verify()
        except Exception as exc:
            raise DataImportError(f"Nie można odczytać obrazu {path.name}: {exc}") from exc
    return file_type


def _open_pdf(path: Path):
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise DataImportError(f"PDF {path.name} jest zabezpieczony hasłem.") from exc
        raise DataImportError(f"Nie można otworzyć PDF {path.name}: {exc}") from exc
    if len(doc) == 0:
        doc.close()
        raise DataImportError(f"PDF {path.name} nie ma stron.")
    return doc


def render_pdf_pages(path: Path, dpi: int, out_dir: Path, prefix: str) -> list[tuple[Path, int, int]]:
    """Render all PDF pages to grayscale PNG. Returns ``(path, width, height)`` per page."""
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    doc = _open_pdf(path)
    try:
        for index in range(len(doc)):
            page = doc[index]
            try:
                image = page.render(scale=dpi / 72.0, grayscale=True).to_pil().convert("L")
            finally:
                page.close()
            target = out_dir / f"{prefix}_p{index + 1:03d}.png"
            image.save(target)
            results.append((target, image.width, image.height))
    finally:
        doc.close()
    return results


class Importer:
    """Imports files into a profile."""

    def __init__(self, repo: DataRepository, settings: ImportSettings | None = None) -> None:
        self.repo = repo
        self.settings = settings or ImportSettings()

    def import_file(self, profile_id: str, path: str | Path, kind: str = "notes",
                    original_name: str | None = None) -> ImportResult:
        """Import one file. Duplicates (same SHA-256 in the profile) are skipped."""
        path = Path(path)
        file_type = validate_file(path, self.settings.max_file_size_mb)
        digest = sha256_file(path)
        existing = self.repo.find_source_by_hash(profile_id, digest)
        if existing:
            return ImportResult(path, existing, skipped=True,
                                message=f"Plik {path.name} był już zaimportowany — pominięto.")
        paths = self.repo.ws.profile_paths(profile_id).ensure()
        source_id = new_id("src")
        name = original_name or path.name
        stored = paths.raw / f"{source_id}_{Path(name).name}"
        if path.resolve() != stored.resolve():
            shutil.copy2(path, stored)
        pages_info: list[tuple[Path, int, int]] = []
        if file_type == "pdf":
            pages_info = render_pdf_pages(stored, self.settings.pdf_dpi, paths.pages, source_id)
        else:
            img = load_image(stored)
            pages_info = [(stored, img.width, img.height)]
        source = self.repo.add_source_file(profile_id, name, stored, digest, file_type, len(pages_info),
                                           source_id=source_id)
        pages =[self.repo.add_page(profile_id, source.id, i, p, w, h, kind=kind) for i, (p, w, h) in enumerate(pages_info)]
        log.info("Zaimportowano plik %s (%s, %d stron) do profilu %s", name, file_type, len(pages), profile_id)
        return ImportResult(path, source, pages, message=f"Zaimportowano {name}: {len(pages)} str.")

    def import_bytes(self, profile_id: str, filename: str, data: bytes, kind: str = "notes") -> ImportResult:
        """Import an uploaded file (Streamlit) — written to a temp file first."""
        ext = Path(filename).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise DataImportError(f"Nieobsługiwany format pliku: {filename}")
        tmp_dir = self.repo.ws.cache_dir / "uploads"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / f"{new_id('up')}{ext}"
        tmp.write_bytes(data)
        try:
            return self.import_file(profile_id, tmp, kind=kind, original_name=Path(filename).name)
        finally:
            tmp.unlink(missing_ok=True)

    def import_paths(self, profile_id: str, inputs: list[str | Path], kind: str = "notes") -> list[ImportResult]:
        """Import files and folders; invalid files are reported, not fatal."""
        results = []
        for path in collect_inputs(inputs, self.settings.recursive):
            try:
                results.append(self.import_file(profile_id, path, kind=kind))
            except DataImportError as exc:
                log.warning("Pominięto plik %s: %s", path.name, exc.message)
                results.append(ImportResult(path, skipped=True, message=exc.describe()))
        return results
