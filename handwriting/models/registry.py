"""Backend registry: create generation backends from configuration."""

from __future__ import annotations

from dataclasses import dataclass

from handwriting.core.config import GlyphRenderSettings, VariationSettings
from handwriting.core.context import AppContext
from handwriting.core.errors import ModelError
from handwriting.generation.glyph_composer import ComposeOptions
from handwriting.models.base import HandwritingModel


@dataclass(frozen=True)
class BackendInfo:
    name: str
    display_name: str
    neural: bool
    available: bool
    message: str


def compose_options(glyph: GlyphRenderSettings, variation: VariationSettings) -> ComposeOptions:
    """Glyph composition options derived from generation settings (switched-off effects → 0)."""
    active = variation.effective()
    return ComposeOptions(
        letter_spacing=glyph.letter_spacing,
        letter_spacing_jitter=active.letter_spacing_jitter,
        size_jitter=active.size_jitter,
        slant_jitter_deg=active.slant_jitter_deg,
        vertical_jitter=active.vertical_jitter,
        missing_policy=glyph.missing_glyph_policy,
        compose_diacritics=glyph.compose_diacritics,
        fallback_font=glyph.fallback_font,
        harmonize=glyph.harmonize,
        stroke_normalization=glyph.stroke_normalization,
        elastic_warp=glyph.elastic_warp if variation.is_on("warp_on") else 0.0,
        ink_texture=glyph.ink_texture,
    )


def create_backend(ctx: AppContext, name: str = "glyph", options: ComposeOptions | None = None) -> HandwritingModel:
    """Instantiate a backend (not yet loaded).

    Only the glyph backend ships with the project; a new backend implements
    :class:`handwriting.models.base.HandwritingModel` and is added here.
    """
    if name == "glyph":
        from handwriting.models.glyph_backend import GlyphBackend

        return GlyphBackend(ctx.repo, options)
    raise ModelError(f"Nieznany backend: {name}", hint="Dostępny backend: glyph.")


def available_backends(ctx: AppContext) -> list[BackendInfo]:  # noqa: ARG001 - kept for new backends
    """Availability of all backends (without loading them)."""
    return [BackendInfo("glyph", "Glify (Twoje litery)", False, True, "zawsze dostępny")]
