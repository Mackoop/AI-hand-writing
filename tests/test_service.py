"""Generation service tests (glyph backend)."""

from __future__ import annotations

import pypdfium2 as pdfium
import pytest
from PIL import Image

from handwriting.core.config import GenerationConfig
from handwriting.core.errors import ExportError
from handwriting.generation.service import GenerationService, default_generation_config

from .conftest import SOURCE_ROOT

EXAMPLE = (SOURCE_ROOT / "examples" / "notatka.md").read_text(encoding="utf-8")


def small_config(**values) -> GenerationConfig:
    cfg = GenerationConfig(**values)
    cfg.page.dpi = 100
    return cfg


def test_default_generation_config(ctx):
    cfg = default_generation_config(ctx)
    assert cfg.page.dpi > 0 and cfg.page.star_footer


def test_compose_example_note_and_export(ctx, glyph_profile, tmp_path):
    service = GenerationService(ctx)
    doc, composer = service.compose(glyph_profile.id, EXAMPLE, small_config())
    assert len(doc.pages) >= 2  # manual \newpage
    kinds = {line.kind for page in doc.pages for line in page.lines}
    assert {"heading", "text", "math_block"} <= kinds
    images = service.render_all(doc, composer)
    assert all(isinstance(img, Image.Image) for img in images)
    # PDF (multi-page), single PNG per page into a directory, stem_NNN for *.png
    pdf = service.export(images, 100, tmp_path / "notatka.pdf")[0]
    assert len(pdfium.PdfDocument(str(pdf))) == len(images)
    pngs = service.export(images, 100, tmp_path / "strony")
    assert len(pngs) == len(images) and pngs[0].name == "strona_001.png"
    named = service.export(images, 100, tmp_path / "out" / "notatka.png")
    assert named[0].name == "notatka_001.png"
    single = service.export(images[:1], 100, tmp_path / "jedna.png")
    assert single[0].name == "jedna.png"
    with pytest.raises(ExportError):
        service.export(images, 100, tmp_path / "x.docx")
    with pytest.raises(ExportError):
        service.export([], 100, tmp_path / "x.pdf")


def test_regenerate_line_changes_only_that_line(ctx, glyph_profile):
    service = GenerationService(ctx)
    doc, composer = service.compose(glyph_profile.id, "Ala ma kota.\n\nDruga linia tekstu.", small_config())
    lines = doc.pages[0].lines
    before = [line.tokens[0].token.ink.alpha.copy() for line in lines]
    composer.regenerate_line(doc, 0, 1)
    assert (lines[0].tokens[0].token.ink.alpha == before[0]).all()
    assert lines[1].regen == 1


def test_backend_is_reused_and_switched(ctx, glyph_profile):
    service = GenerationService(ctx)
    first = service.backend(glyph_profile.id, small_config())
    assert service.backend(glyph_profile.id, small_config()) is first
    assert first.status().details["glyph_variants"] > 50
    service.unload()
    assert service.loaded_backend is None


def test_render_formula_and_missing_glyph_warnings(ctx, profile):
    service = GenerationService(ctx)
    ink = service.render_formula(profile.id, r"\frac{a}{b}", small_config())
    assert ink.height > 10
    assert ink.warnings  # empty library → font fallback is reported, never silent


def test_unknown_profile(ctx, glyph_profile):
    service = GenerationService(ctx)
    from handwriting.core.errors import ProfileNotFoundError

    with pytest.raises(ProfileNotFoundError):
        service.compose("brak_profilu", "tekst", small_config())
