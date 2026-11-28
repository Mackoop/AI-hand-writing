"""High-level generation service shared by the CLI and the Streamlit UI.

Keeps one glyph backend loaded and builds the math renderer from the
profile's glyph library: text and formulas are composed from the profile's
handwritten glyphs.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

import numpy as np
from PIL import Image

from handwriting.core.config import GenerationConfig, load_config
from handwriting.core.context import AppContext
from handwriting.core.errors import ExportError
from handwriting.core.ink import InkImage
from handwriting.export.pdf import export_pdf
from handwriting.export.png import export_page_png, export_pages_png
from handwriting.generation.composer import NoteComposer, ProgressFn
from handwriting.generation.glyph_composer import GlyphComposer
from handwriting.generation.glyph_library import GlyphLibrary
from handwriting.generation.layout import ComposedDocument
from handwriting.math.layout import MathRenderer
from handwriting.models.base import HandwritingModel
from handwriting.models.registry import compose_options, create_backend
from handwriting.utils.images import alpha_preview, hex_to_rgb

log = logging.getLogger(__name__)

def default_generation_config(ctx: AppContext) -> GenerationConfig:
    """``configs/generate.yaml`` of the workspace (or built-in defaults)."""
    path = ctx.workspace.configs_dir / "generate.yaml"
    return load_config(GenerationConfig, path) if path.exists() else GenerationConfig()


def ink_to_image(ink: InkImage, config: GenerationConfig, padding: int = 24) -> Image.Image:
    """Ink on the page's paper colour (formula previews and PNG export)."""
    alpha = np.pad(ink.alpha, padding)
    return alpha_preview(alpha, color=hex_to_rgb(config.page.ink_color), background=hex_to_rgb(config.page.paper_color))


class GenerationService:
    """Creates backends, composes notes and exports them."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self._backend: HandwritingModel | None = None
        self._lock = threading.RLock()

    # ------------------------------------------------------------- backends
    def backend(self, profile_id: str, config: GenerationConfig) -> HandwritingModel:
        """Loaded glyph backend with the profile's current library (reused between calls)."""
        options = compose_options(config.glyph, config.variation)
        with self._lock:
            if self._backend is None:
                backend = create_backend(self.ctx, "glyph", options)
                backend.load_model()
                self._backend = backend
            backend = self._backend
            backend.set_options(options)  # type: ignore[attr-defined]
            backend.load_writer_profile(profile_id)  # the library may have changed
            return backend

    def unload(self) -> None:
        """Release the loaded backend."""
        with self._lock:
            if self._backend is not None:
                self._backend.unload_model()
            self._backend = None

    @property
    def loaded_backend(self) -> HandwritingModel | None:
        return self._backend

    # -------------------------------------------------------------- helpers
    def glyph_composer(self, profile_id: str, config: GenerationConfig) -> GlyphComposer:
        library = GlyphLibrary.from_repository(self.ctx.repo, profile_id)
        return GlyphComposer(library, compose_options(config.glyph, config.variation))

    def math_renderer(self, profile_id: str, config: GenerationConfig) -> MathRenderer:
        return MathRenderer(self.glyph_composer(profile_id, config))

    def composer(self, profile_id: str, config: GenerationConfig) -> NoteComposer:
        backend = self.backend(profile_id, config)
        return NoteComposer(backend, config, self.math_renderer(profile_id, config))

    # ----------------------------------------------------------- generation
    def compose(self, profile_id: str, source: str, config: GenerationConfig,
                progress: ProgressFn | None = None) -> tuple[ComposedDocument, NoteComposer]:
        """Compose a note; the returned composer regenerates lines/pages of the document."""
        self.ctx.profiles.get(profile_id)  # readable error for unknown profiles
        with self._lock:
            composer = self.composer(profile_id, config)
            doc = composer.compose(source, progress)
        log.info("Wygenerowano notatkę: %d stron, backend %s", len(doc.pages), doc.backend)
        return doc, composer

    @staticmethod
    def render_all(doc: ComposedDocument, composer: NoteComposer) -> list[Image.Image]:
        return [composer.render_page(doc, i) for i in range(len(doc.pages))]

    def generate_note(self, profile_id: str, source: str, config: GenerationConfig,
                      progress: ProgressFn | None = None) -> tuple[ComposedDocument, list[Image.Image]]:
        doc, composer = self.compose(profile_id, source, config, progress)
        return doc, self.render_all(doc, composer)

    def render_formula(self, profile_id: str, latex: str, config: GenerationConfig, seed: int | None = None,
                       display: bool = True) -> InkImage:
        """A single formula in the profile's handwriting (for the Math screen / CLI)."""
        x_height = config.page.x_height_mm * config.page.dpi / 25.4
        scale = 1.1 if display else 1.0
        return self.math_renderer(profile_id, config).render(
            latex, x_height * scale, config.seed if seed is None else seed, display)

    # --------------------------------------------------------------- export
    def output_dir(self, profile_id: str) -> Path:
        path = self.ctx.workspace.profile_outputs_dir(profile_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @staticmethod
    def export(images: list[Image.Image], dpi: int, out: str | Path, title: str = "Notatki") -> list[Path]:
        """Export by target: ``*.pdf`` (multi-page), ``*.png`` or a directory (one PNG per page).

        ``*.png`` with several pages writes ``<stem>_001.png``, ``<stem>_002.png``...
        """
        if not images:
            raise ExportError("Brak stron do eksportu.")
        out = Path(out)
        suffix = out.suffix.lower()
        if suffix == ".pdf":
            return [export_pdf(images, out, dpi, title=title)]
        if suffix == ".png":
            if len(images) == 1:
                return [export_page_png(images[0], out, dpi)]
            return export_pages_png(images, out.parent, dpi, stem=out.stem)
        if suffix:
            raise ExportError(f"Nieobsługiwany format eksportu: {suffix}", hint="Użyj .pdf, .png albo katalogu.")
        return export_pages_png(images, out, dpi)
