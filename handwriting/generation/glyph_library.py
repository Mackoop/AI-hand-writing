"""In-memory glyph library of a profile (handwritten character variants)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from handwriting.core.charset import glyph_lookup_candidates
from handwriting.core.ink import InkImage
from handwriting.utils.images import load_gray

log = logging.getLogger(__name__)


@dataclass
class GlyphVariant:
    """One scanned variant of a character, stored as an alpha mask."""

    id: str
    char: str
    alpha: np.ndarray
    baseline: float
    x_height: float
    source: str = "manual"

    def ink(self) -> InkImage:
        return InkImage(self.alpha, self.baseline, self.x_height, meta={"glyph_id": self.id, "char": self.char})


class GlyphLibrary:
    """Character → list of variants.

    Glyph images on disk are grayscale PNGs where **white = ink** (alpha
    masks), which keeps the stroke texture from the scan.
    """

    def __init__(self, variants: dict[str, list[GlyphVariant]] | None = None) -> None:
        self._variants: dict[str, list[GlyphVariant]] = variants or {}
        self._harmonized: dict[float, GlyphLibrary] = {}
        self.report: "HarmonizeReport | None" = None  # noqa: F821 — set on harmonized copies

    @classmethod
    def from_repository(cls, repo: "DataRepository", profile_id: str) -> "GlyphLibrary":  # noqa: F821
        """Load all approved glyphs of a profile."""
        variants: dict[str, list[GlyphVariant]] = {}
        broken = 0
        for glyph in repo.list_glyphs(profile_id, status="approved"):
            path = repo.ws.abs(glyph.image_path)
            try:
                alpha = load_gray(path)
            except (OSError, ValueError):
                broken += 1
                continue
            variants.setdefault(glyph.char, []).append(
                GlyphVariant(glyph.id, glyph.char, alpha, glyph.baseline, glyph.x_height, glyph.source))
        if broken:
            log.warning("Pominięto %d glifów z nieczytelnymi plikami (profil %s)", broken, profile_id)
        return cls(variants)

    def add(self, variant: GlyphVariant) -> None:
        self._variants.setdefault(variant.char, []).append(variant)
        self._harmonized.clear()

    def items(self) -> list[tuple[str, list[GlyphVariant]]]:
        """Characters with their own variants (no typographic equivalents)."""
        return [(c, list(v)) for c, v in self._variants.items() if v]

    def harmonized(self, stroke_strength: float = 0.8) -> "GlyphLibrary":
        """Cleaned-up copy used for composing (see :mod:`handwriting.generation.glyph_harmonize`)."""
        key = round(float(stroke_strength), 3)
        cached = self._harmonized.get(key)
        if cached is None:
            from handwriting.generation.glyph_harmonize import harmonize

            cached, report = harmonize(self, stroke_strength)
            cached.report = report
            self._harmonized[key] = cached
        return cached

    def chars(self) -> set[str]:
        return {c for c, v in self._variants.items() if v}

    def variants(self, char: str) -> list[GlyphVariant]:
        """Variants for ``char`` including typographic equivalents (e.g. − for -)."""
        for candidate in glyph_lookup_candidates(char):
            found = self._variants.get(candidate)
            if found:
                return found
        return []

    def has(self, char: str) -> bool:
        return bool(self.variants(char))

    def missing(self, text: str) -> set[str]:
        """Characters of ``text`` without any variant (spaces ignored)."""
        return {c for c in text if not c.isspace() and not self.has(c)}

    def counts(self) -> dict[str, int]:
        return {c: len(v) for c, v in self._variants.items()}

    def median_x_height(self) -> float:
        values = [v.x_height for vs in self._variants.values() for v in vs if v.x_height > 0]
        return float(np.median(values)) if values else 0.0

    def __len__(self) -> int:
        return sum(len(v) for v in self._variants.values())

    @staticmethod
    def load_variant_file(path: str | Path, char: str, baseline: float, x_height: float) -> GlyphVariant:
        return GlyphVariant(Path(path).stem, char, load_gray(path), baseline, x_height)
