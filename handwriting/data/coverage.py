"""Alphabet coverage analysis: which characters the profile already has."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from handwriting.core.charset import CATEGORIES, category_of
from handwriting.data.repository import DataRepository, SampleFilter

_LATEX_COMMAND = re.compile(r"\\[A-Za-z]+")
_LATEX_SYNTAX = set("{}^_\\&")


@dataclass
class CharCoverage:
    char: str
    category: str | None
    in_samples: int  # occurrences in approved transcriptions
    glyphs: int  # approved glyph variants in the library

    @property
    def total(self) -> int:
        return self.in_samples + self.glyphs

    def status(self, rare_threshold: int) -> str:
        if self.total == 0:
            return "brak"
        if self.total < rare_threshold:
            return "rzadki"
        return "ok"


@dataclass
class CategoryCoverage:
    key: str
    label: str
    chars: list[CharCoverage]

    def percent(self) -> float:
        if not self.chars:
            return 0.0
        return 100.0 * sum(1 for c in self.chars if c.total > 0) / len(self.chars)


@dataclass
class CoverageReport:
    categories: list[CategoryCoverage]
    rare_threshold: int
    other_chars: list[CharCoverage] = field(default_factory=list)

    def missing(self) -> list[str]:
        return [c.char for cat in self.categories for c in cat.chars if c.total == 0]

    def rare(self) -> list[str]:
        return [c.char for cat in self.categories for c in cat.chars if 0 < c.total < self.rare_threshold]

    def overall_percent(self) -> float:
        chars = [c for cat in self.categories for c in cat.chars]
        return 100.0 * sum(1 for c in chars if c.total > 0) / max(1, len(chars))

    def glyph_missing(self) -> list[str]:
        """Characters without any handwritten glyph (matters for the glyph backend)."""
        return [c.char for cat in self.categories for c in cat.chars if c.glyphs == 0]

    def rows(self) -> list[dict]:
        out = []
        for cat in self.categories:
            for c in cat.chars:
                out.append({"kategoria": cat.label, "znak": c.char, "w próbkach": c.in_samples,
                            "glify": c.glyphs, "status": c.status(self.rare_threshold)})
        return out


def count_text_chars(texts: list[str]) -> Counter:
    counter: Counter = Counter()
    for text in texts:
        counter.update(c for c in text if not c.isspace())
    return counter


def count_latex_chars(texts: list[str]) -> Counter:
    """Count visible characters of LaTeX sources (commands and syntax removed)."""
    counter: Counter = Counter()
    for text in texts:
        stripped = _LATEX_COMMAND.sub(" ", text)
        counter.update(c for c in stripped if not c.isspace() and c not in _LATEX_SYNTAX)
    return counter


def analyze_coverage(repo: DataRepository, profile_id: str, rare_threshold: int = 3,
                     approved_only: bool = True) -> CoverageReport:
    """Build the coverage report for a profile."""
    flt = SampleFilter(status="approved" if approved_only else "all")
    samples = repo.list_samples(profile_id, flt)
    counts = count_text_chars([s.transcription for s in samples if s.content_type == "text"])
    counts += count_latex_chars([s.transcription for s in samples if s.content_type == "math"])
    glyphs = repo.glyph_counts(profile_id)
    categories = []
    known: set[str] = set()
    for cat in CATEGORIES:
        chars = [CharCoverage(ch, cat.key, counts.get(ch, 0), glyphs.get(ch, 0)) for ch in dict.fromkeys(cat.chars)]
        known.update(cat.chars)
        categories.append(CategoryCoverage(cat.key, cat.label, chars))
    others = sorted((set(counts) | set(glyphs)) - known)
    other_cov = [CharCoverage(ch, category_of(ch), counts.get(ch, 0), glyphs.get(ch, 0)) for ch in others]
    return CoverageReport(categories, rare_threshold, other_cov)
