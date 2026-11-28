"""Common interface of handwriting generation backends.

Every backend implements
:class:`HandwritingModel`. The page composer only relies on
:meth:`HandwritingModel.generate_words`, so backends are interchangeable.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from handwriting.core.errors import ModelNotLoadedError
from handwriting.core.ink import InkImage, hstack_on_baseline
from handwriting.utils.seed import derive_seed
from handwriting.utils.text import split_words

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelCapabilities:
    """What a backend can do (shown in the UI, checked before actions)."""

    generation_unit: str  # "glyph" or "word"
    neural: bool = False


@dataclass
class ModelStatus:
    """Runtime status of a backend instance."""

    name: str
    available: bool
    loaded: bool = False
    profile_id: str | None = None
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)


class HandwritingModel(ABC):
    """Abstract handwriting generation backend.

    Lifecycle: ``load_model()`` → ``load_writer_profile(profile_id)`` →
    ``generate_*()`` → ``unload_model()``.
    """

    name: str = "base"
    display_name: str = "Backend"
    capabilities: ModelCapabilities = ModelCapabilities(generation_unit="glyph")

    def __init__(self) -> None:
        self._loaded = False
        self.profile_id: str | None = None

    # ------------------------------------------------------------ lifecycle
    @property
    def is_loaded(self) -> bool:
        return self._loaded

    @abstractmethod
    def load_model(self) -> None:
        """Load resources (e.g. the glyph library). Must raise a readable error when impossible."""

    @abstractmethod
    def unload_model(self) -> None:
        """Release memory."""

    @abstractmethod
    def load_writer_profile(self, profile_id: str) -> None:
        """Load style data of a profile (glyph library or style references)."""

    @abstractmethod
    def status(self) -> ModelStatus:
        """Describe availability and state."""

    def _require_ready(self) -> None:
        if not self._loaded:
            raise ModelNotLoadedError(f"Model {self.display_name} nie jest załadowany.",
                                      hint="Wywołaj load_model() (w UI: przycisk „Załaduj model”).")
        if self.profile_id is None:
            raise ModelNotLoadedError("Nie wybrano profilu pisma dla modelu.",
                                      hint="Wywołaj load_writer_profile(profile_id).")

    # ----------------------------------------------------------- generation
    @abstractmethod
    def generate_words(self, words: list[str], seeds: list[int], x_height_px: float) -> list[InkImage]:
        """Generate one ink image per word.

        Args:
            words: words without spaces.
            seeds: one seed per word (same seed → same result).
            x_height_px: desired x-height in output pixels.
        """

    def generate_word(self, word: str, seed: int = 0, x_height_px: float = 24.0) -> InkImage:
        """Generate a single word."""
        return self.generate_words([word], [seed], x_height_px)[0]

    def generate_line(self, text: str, seed: int = 0, x_height_px: float = 24.0,
                      word_spacing: float = 0.8, spacing_jitter: float = 0.15) -> InkImage:
        """Generate a line of text: words aligned on a common baseline."""
        words = split_words(text)
        if not words:
            return InkImage.blank(1, int(x_height_px * 3), x_height_px * 2, x_height_px)
        seeds = [derive_seed(seed, "word", i, w) for i, w in enumerate(words)]
        inks = self.generate_words(words, seeds, x_height_px)
        rng = np.random.default_rng(derive_seed(seed, "spacing"))
        parts: list[tuple[InkImage, int]] = []
        x = 0
        for ink in inks:
            parts.append((ink, x))
            gap = word_spacing * x_height_px * (1.0 + rng.normal(0.0, spacing_jitter))
            x += ink.width + int(max(gap, 0.3 * x_height_px))
        line = hstack_on_baseline(parts, x_height=x_height_px)
        return line

    def generate_text(self, text: str, seed: int = 0, x_height_px: float = 24.0, **kwargs: Any) -> list[InkImage]:
        """Generate multi-line text; one :class:`InkImage` per input line."""
        return [self.generate_line(line, derive_seed(seed, "line", i), x_height_px, **kwargs)
                for i, line in enumerate(text.splitlines())]
