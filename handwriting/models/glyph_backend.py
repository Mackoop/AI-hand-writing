"""Glyph backend — fallback/baseline generator built from real handwriting samples.

It does not use a neural network: words are composed from the profile's
library of scanned character variants (see :mod:`handwriting.generation.glyph_composer`).
It works on any machine, needs no downloads and is used for mathematics.
"""

from __future__ import annotations

import logging

import numpy as np

from handwriting.core.errors import ModelNotLoadedError
from handwriting.core.ink import InkImage
from handwriting.generation.glyph_composer import ComposeOptions, GlyphComposer
from handwriting.generation.glyph_library import GlyphLibrary
from handwriting.models.base import HandwritingModel, ModelCapabilities, ModelStatus

log = logging.getLogger(__name__)


class GlyphBackend(HandwritingModel):
    """Handwriting from the profile's glyph library."""

    name = "glyph"
    display_name = "Glify (bez sieci neuronowej)"
    capabilities = ModelCapabilities(generation_unit="glyph")

    def __init__(self, repo: "DataRepository | None" = None,  # noqa: F821
                 options: ComposeOptions | None = None, library: GlyphLibrary | None = None) -> None:
        super().__init__()
        self.repo = repo
        self.options = options or ComposeOptions()
        self.library = library
        self.composer: GlyphComposer | None = None
        if library is not None:
            self.composer = GlyphComposer(library, self.options)

    def load_model(self) -> None:
        self._loaded = True

    def unload_model(self) -> None:
        self._loaded = False

    def load_writer_profile(self, profile_id: str) -> None:
        if self.repo is None and self.library is None:
            raise ModelNotLoadedError("Backend glifowy nie ma dostępu do repozytorium danych.")
        if self.repo is not None:
            self.library = GlyphLibrary.from_repository(self.repo, profile_id)
        self.composer = GlyphComposer(self.library, self.options)  # type: ignore[arg-type]
        self.profile_id = profile_id
        log.info("Backend glifowy: profil %s, %d wariantów znaków", profile_id, len(self.library or []))

    def set_options(self, options: ComposeOptions) -> None:
        self.options = options
        if self.library is not None:
            self.composer = GlyphComposer(self.library, options)

    def status(self) -> ModelStatus:
        count = len(self.library) if self.library is not None else 0
        return ModelStatus(
            name=self.name, available=True, loaded=self._loaded, profile_id=self.profile_id,
            message=f"{count} wariantów znaków w bibliotece" if self.library is not None else "gotowy",
            details={"glyph_variants": count},
        )

    def generate_words(self, words: list[str], seeds: list[int], x_height_px: float) -> list[InkImage]:
        self._require_ready()
        assert self.composer is not None
        results = []
        for word, seed in zip(words, seeds):
            rng = np.random.default_rng(seed)
            ink = self.composer.compose_word(word, x_height_px, rng)
            ink.meta.update({"backend": self.name, "seed": seed})
            results.append(ink)
        return results

    def missing_chars(self, text: str) -> set[str]:
        """Characters of ``text`` without handwritten glyphs."""
        return self.library.missing(text) if self.library is not None else set(text) - {" "}
