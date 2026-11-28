"""Multi-page PDF export (minimal writer, standard library + Pillow only).

Pages are embedded as images at their native resolution; the PDF page size
is computed from the image size and DPI, so a 300-dpi A4 render becomes an
exact A4 page suitable for printing, tablets and archiving. ``lossless=True``
embeds the pixels Flate-compressed (archival quality), otherwise JPEG with the
given quality (smaller files).
"""

from __future__ import annotations

import io
import zlib
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from PIL import Image

from handwriting import __version__
from handwriting.core.errors import ExportError


def _text(value: str) -> bytes:
    """PDF text string (UTF-16BE with BOM, works for Polish characters)."""
    return b"<FEFF" + value.encode("utf-16-be").hex().upper().encode("ascii") + b">"


def _image_object(image: Image.Image, lossless: bool, jpeg_quality: int) -> tuple[bytes, bytes]:
    """``(dictionary, stream)`` of one image XObject."""
    gray = image.mode in ("L", "1")
    pixels = image.convert("L" if gray else "RGB")
    if lossless:
        data, filt = zlib.compress(pixels.tobytes(), 6), b"/FlateDecode"
    else:
        buffer = io.BytesIO()
        pixels.save(buffer, format="JPEG", quality=jpeg_quality, subsampling=0, optimize=True)
        data, filt = buffer.getvalue(), b"/DCTDecode"
    colorspace = b"/DeviceGray" if gray else b"/DeviceRGB"
    head = (b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace %s /BitsPerComponent 8 "
            b"/Filter %s /Length %d >>" % (pixels.width, pixels.height, colorspace, filt, len(data)))
    return head, data


def pdf_bytes(images: Sequence[Image.Image], dpi: int, title: str = "Notatki", lossless: bool = True,
              jpeg_quality: int = 92) -> bytes:
    """Build a PDF document in memory (one image per page)."""
    if not images:
        raise ExportError("Brak stron do eksportu.")
    if not 72 <= dpi <= 1200:
        raise ExportError(f"Niepoprawne DPI: {dpi}")
    try:
        objects: list[bytes] = []  # objects[i] is object number i + 1

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects)

        catalog = add(b"")  # filled once the page tree number is known
        pages = add(b"")
        kids = []
        for image in images:
            width_pt, height_pt = image.width / dpi * 72.0, image.height / dpi * 72.0
            head, data = _image_object(image, lossless, jpeg_quality)
            img = add(head + b"\nstream\n" + data + b"\nendstream")
            draw = b"q %.3f 0 0 %.3f 0 0 cm /Im0 Do Q" % (width_pt, height_pt)
            content = add(b"<< /Length %d >>\nstream\n" % len(draw) + draw + b"\nendstream")
            kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.3f %.3f] "
                            b"/Resources << /XObject << /Im0 %d 0 R >> >> /Contents %d 0 R >>"
                            % (pages, width_pt, height_pt, img, content)))
        objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages
        objects[pages - 1] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                              + b"] /Count %d >>" % len(kids))
        now = datetime.now().strftime("D:%Y%m%d%H%M%S").encode("ascii")
        info = add(b"<< /Title " + _text(title) + b" /Creator " + _text(f"AI-hand-writing {__version__}")
                   + b" /Producer " + _text("AI-hand-writing") + b" /CreationDate (" + now + b") >>")

        out = io.BytesIO()
        out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for number, body in enumerate(objects, start=1):
            offsets.append(out.tell())
            out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
        xref = out.tell()
        out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
        for offset in offsets:
            out.write(b"%010d 00000 n \n" % offset)
        out.write(b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                  % (len(objects) + 1, catalog, info, xref))
        return out.getvalue()
    except Exception as exc:
        raise ExportError(f"Nie udało się utworzyć PDF: {exc}") from exc


def export_pdf(images: Sequence[Image.Image], path: str | Path, dpi: int, title: str = "Notatki",
               lossless: bool = True, jpeg_quality: int = 92) -> Path:
    """Write a multi-page PDF file."""
    path = Path(path)
    data = pdf_bytes(images, dpi, title, lossless, jpeg_quality)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError as exc:
        raise ExportError(f"Nie udało się zapisać PDF {path}: {exc}") from exc
    return path
