"""Optional OCR/HTR engines used to compute CER/WER of generated text.

Engines are optional and run locally:

* ``tesseract`` — requires the Tesseract program with Polish data (``pol``)
  and ``pip install pytesseract``. Tesseract is designed for print, so its
  results on handwriting are only a rough legibility signal.

No engine is required for the rest of the application.
"""

from __future__ import annotations

import logging
import shutil
from typing import Protocol

import numpy as np
from PIL import Image

from handwriting.core.errors import DependencyMissingError

log = logging.getLogger(__name__)


class OcrEngine(Protocol):
    name: str

    def recognize(self, image: np.ndarray) -> str: ...


class TesseractEngine:
    name = "tesseract"

    def __init__(self, lang: str = "pol") -> None:
        try:
            import pytesseract
        except ImportError as exc:
            raise DependencyMissingError("Brak pakietu pytesseract.", hint="pip install -e \".[ocr]\"") from exc
        if shutil.which("tesseract") is None and not getattr(pytesseract.pytesseract, "tesseract_cmd", None):
            raise DependencyMissingError("Nie znaleziono programu tesseract.",
                                         hint="Zainstaluj Tesseract OCR z danymi języka polskiego (pol).")
        self._tess = pytesseract
        self.lang = lang

    def recognize(self, image: np.ndarray) -> str:
        return self._tess.image_to_string(Image.fromarray(image), lang=self.lang, config="--psm 7").strip()


def create_engine(name: str, **kwargs) -> OcrEngine:
    if name == "tesseract":
        return TesseractEngine(**kwargs)
    raise DependencyMissingError(f"Nieznany silnik OCR: {name}", hint="Dostępny: tesseract.")
