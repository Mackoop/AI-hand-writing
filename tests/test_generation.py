"""Fallback (glyph) generator, document parser, page layout and export tests."""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from PIL import Image

from handwriting.core.config import (
    VARIATION_EFFECTS,
    GenerationConfig,
    GlyphRenderSettings,
    PageSettings,
    VariationSettings,
)
from handwriting.core.errors import GenerationError
from handwriting.core.ink import InkImage, estimate_metrics
from handwriting.export.pdf import export_pdf, pdf_bytes
from handwriting.export.png import export_page_png, export_pages_png, pages_zip_bytes
from handwriting.generation.composer import NoteComposer
from handwriting.generation.document import parse_document, parse_inlines
from handwriting.generation.glyph_composer import ComposeOptions, GlyphComposer
from handwriting.generation.glyph_harmonize import stroke_width
from handwriting.generation.glyph_library import GlyphVariant
from handwriting.generation.layout import LineVariation, PageGeometry
from handwriting.models.glyph_backend import GlyphBackend
from handwriting.models.registry import compose_options

from .conftest import make_library


@pytest.fixture()
def backend(glyph_library):
    b = GlyphBackend(library=glyph_library)
    b.load_model()
    b.load_writer_profile("test")
    return b


def test_word_variants_differ_between_seeds(backend):
    a = backend.generate_word("notatka", seed=1, x_height_px=30)
    b = backend.generate_word("notatka", seed=2, x_height_px=30)
    c = backend.generate_word("notatka", seed=1, x_height_px=30)
    assert a.alpha.shape == c.alpha.shape and np.array_equal(a.alpha, c.alpha)  # deterministic
    assert a.alpha.shape != b.alpha.shape or not np.array_equal(a.alpha, b.alpha)
    assert not a.warnings


def test_same_letter_uses_different_variants(glyph_library):
    composer = GlyphComposer(glyph_library, ComposeOptions(slant_jitter_deg=0, size_jitter=0, vertical_jitter=0))
    last: dict[str, str] = {}
    rng = np.random.default_rng(0)
    ids = []
    for _ in range(4):
        ink, _ = composer.glyph("a", 30, rng, last)
        ids.append(last["a"])
    assert all(x != y for x, y in zip(ids, ids[1:]))  # never the same variant twice in a row


def test_x_height_scaling(backend):
    small = backend.generate_word("mama", seed=3, x_height_px=20)
    big = backend.generate_word("mama", seed=3, x_height_px=40)
    assert big.width > small.width * 1.6
    assert big.x_height == 40


def test_missing_glyph_policies():
    lib = make_library(chars="abcz")
    for policy, expect in [("font", "czcionki"), ("placeholder", "prostokąt"), ("skip", "pominięto")]:
        comp = GlyphComposer(lib, ComposeOptions(missing_policy=policy))
        ink = comp.compose_word("aψb", 30, np.random.default_rng(0))
        assert any(expect in w for w in ink.warnings), (policy, ink.warnings)
    with pytest.raises(GenerationError):
        GlyphComposer(lib, ComposeOptions(missing_policy="error")).compose_word("ψ", 30, np.random.default_rng(0))


def test_polish_diacritic_composition_warns():
    lib = make_library(chars="azc")
    comp = GlyphComposer(lib, ComposeOptions(missing_policy="error"))
    ink = comp.compose_word("żą", 30, np.random.default_rng(0))
    assert ink.width > 0
    assert sum("złożono" in w for w in ink.warnings) == 2
    comp_no = GlyphComposer(lib, ComposeOptions(missing_policy="skip", compose_diacritics=False))
    assert any("pominięto" in w for w in comp_no.compose_word("ż", 30, np.random.default_rng(0)).warnings)


def test_ink_transformations_keep_baseline():
    alpha = np.zeros((60, 40), np.uint8)
    alpha[10:45, 10:30] = 255  # a block standing on baseline y=45
    ink = InkImage(alpha, 45.0, 20.0)
    sheared = ink.sheared(0.2)
    assert sheared.baseline == 45.0
    assert sheared.width > 20
    bl, xh = estimate_metrics(alpha)
    assert abs(bl - 45) <= 2


def test_warp_changes_shape_but_keeps_baseline():
    alpha = np.zeros((60, 40), np.uint8)
    alpha[10:45, 18:23] = 255
    ink = InkImage(alpha, 45.0, 20.0)
    a = ink.transformed(1.0, warp=0.05, rng=np.random.default_rng(1))
    b = ink.transformed(1.0, warp=0.05, rng=np.random.default_rng(2))
    assert a.alpha.shape != b.alpha.shape or not np.array_equal(a.alpha, b.alpha)
    for warped in (a, b):
        ys = np.flatnonzero((warped.alpha > 60).any(axis=1))
        assert abs(ys.max() + 1 - warped.baseline) <= 3  # still stands on the baseline


def _column_edges(ink: InkImage) -> tuple[float, float]:
    """Sub-pixel top and bottom edge of the ink in the middle column."""
    col = ink.alpha[:, ink.width // 2].astype(float) / 255
    rows = np.flatnonzero(col > 0)
    return rows[0] + 1 - col[rows[0]], rows[-1] + col[rows[-1]]


def test_transform_is_sub_pixel_exact_and_slant_keeps_strokes_sharp():
    alpha = np.zeros((100, 60), np.uint8)
    alpha[20:80, 25:35] = 255  # a block standing on the baseline y=80
    ink = InkImage(alpha, 80.0, 40.0)
    for shift in (0.0, 0.4, -0.3, 1.3):
        out = ink.transformed(0.3, shift_y=shift)
        top, bottom = _column_edges(out)
        assert out.baseline == int(out.baseline)  # whole-pixel baseline for placement...
        assert bottom == pytest.approx(out.baseline + shift, abs=0.08)  # ...the letter stands shift px below it
        assert bottom - top == pytest.approx(18.0, abs=0.15)

    def solid_share(img: InkImage) -> float:
        return float((img.alpha > 200).sum() / max(1, (img.alpha > 40).sum()))

    stroke = np.zeros((200, 120), np.uint8)
    cv2.line(stroke, (30, 40), (90, 160), 255, 12)
    ink = InkImage(stroke, 160.0, 80.0)
    straight = ink.transformed(0.25)
    slanted = ink.transformed(0.25, shear=0.05)
    assert solid_share(slanted) > 0.9 * solid_share(straight)  # slanting does not blur the small glyph


def _ink_bottom(variant: GlyphVariant) -> int:
    return int(np.flatnonzero((variant.alpha > 60).any(axis=1)).max()) + 1


def test_variation_switches_zero_only_their_own_effect():
    settings = VariationSettings(slant_on=False, warp_on=False)
    active = settings.effective()
    assert active.slant_jitter_deg == 0 and settings.slant_jitter_deg == 0.5  # the amount is kept for later
    assert active.size_jitter == settings.size_jitter and active.baseline_drift_mm == settings.baseline_drift_mm
    options = compose_options(GlyphRenderSettings(), settings)
    assert options.slant_jitter_deg == 0 and options.elastic_warp == 0 and options.size_jitter > 0
    off = VariationSettings(enabled=False).effective()
    assert all(getattr(off, amount) == 0 for amount in VARIATION_EFFECTS.values())
    assert compose_options(GlyphRenderSettings(), VariationSettings(enabled=False)).elastic_warp == 0


def test_switching_one_effect_keeps_the_letters_and_the_other_effects(glyph_library):
    def run(**jitter):
        options = ComposeOptions(**{"letter_spacing_jitter": 0.0, "size_jitter": 0.0, "slant_jitter_deg": 0.0,
                                    "vertical_jitter": 0.0, "elastic_warp": 0.0, **jitter})
        composer = GlyphComposer(glyph_library, options)
        picked, inks = [], []
        pick, glyph = composer._pick, composer.glyph

        def record_pick(*args):
            variant = pick(*args)
            picked.append(variant.id)
            return variant

        def record_glyph(*args, **kwargs):
            ink, warnings = glyph(*args, **kwargs)
            inks.append(ink.alpha)
            return ink, warnings

        composer._pick, composer.glyph = record_pick, record_glyph
        word = composer.compose_word("notatka", 30, np.random.default_rng(5))
        return picked, inks, word

    plain, _, _ = run()
    shaped_picks, shaped, _ = run(size_jitter=0.04, vertical_jitter=0.03, elastic_warp=0.035)
    spaced_picks, spaced, _ = run(size_jitter=0.04, vertical_jitter=0.03, elastic_warp=0.035,
                                  letter_spacing_jitter=0.2)
    slanted_picks, _, _ = run(slant_jitter_deg=3.0)
    assert plain == shaped_picks == spaced_picks == slanted_picks  # the same variants whatever is switched on
    assert all(np.array_equal(a, b) for a, b in zip(shaped, spaced))  # letter spacing leaves the letters alone


def test_layout_switches_are_independent():
    geometry = PageGeometry.from_settings(PageSettings())

    def line(**switches):
        return LineVariation(VariationSettings(**switches), geometry, np.random.default_rng(3))

    full, no_gaps, off = line(), line(word_spacing_on=False), line(enabled=False)
    assert no_gaps.word_gap(10.0) == 10.0 and full.word_gap(10.0) != 10.0
    assert no_gaps.angle == full.angle != 0 and no_gaps.ragged == full.ragged > 0
    assert off.angle == 0 and off.ragged == 0 and off.drift(200.0, 1000.0) == 0


def test_harmonize_rejects_mislabelled_line_glyph_and_reanchors():
    lib = make_library(chars="acemnop", variants=3)
    o = lib.variants("o")[0]
    lib.add(GlyphVariant("bad_p", "p", o.alpha, o.baseline, o.x_height, "line"))  # an "o" labelled as "p"
    n = lib.variants("n")[0]
    lib.add(GlyphVariant("floating_n", "n", n.alpha, _ink_bottom(n) + 5.0, n.x_height))  # 5 px above its baseline
    harmonized = lib.harmonized()
    assert [vid for vid, _ in harmonized.report.rejected["p"]] == ["bad_p"]
    assert "bad_p" not in {v.id for v in harmonized.variants("p")}
    fixed = next(v for v in harmonized.variants("n") if v.id == "floating_n")
    assert abs(_ink_bottom(fixed) - fixed.baseline) <= 1
    assert lib.harmonized() is harmonized  # cached


def _ink_rows(variant: GlyphVariant) -> tuple[float, float]:
    """Ink top and bottom relative to the baseline (× x-height, bottom positive below the line)."""
    rows = np.flatnonzero((variant.alpha > 60).any(axis=1))
    return (variant.baseline - rows.min()) / variant.x_height, (rows.max() + 1 - variant.baseline) / variant.x_height


def test_harmonize_puts_punctuation_where_it_belongs():
    lib = make_library(chars="acemnorsuz", variants=2)
    xh = 30.0

    def mark(char: str, boxes: list[tuple[int, int, int, int]], baseline: float) -> None:
        alpha = np.zeros((120, 40), np.uint8)
        for y0, y1, x0, x1 in boxes:
            alpha[y0:y1, x0:x1] = 255
        lib.add(GlyphVariant(f"{char}_cell", char, alpha, baseline, xh))

    mark(":", [(40, 46, 15, 21), (58, 64, 15, 21)], 76.0)  # colon floating 12 px (0.4 x-height) above the line
    mark("!", [(20, 70, 16, 21), (84, 90, 15, 21)], 80.0)  # dot of "!" 10 px below the line
    mark("-", [(50, 54, 5, 30)], 80.0)  # hyphen at the top of the letters
    mark(",", [(70, 80, 15, 20)], 70.0)  # comma written entirely above the line
    harmonized = lib.harmonized()
    body = float(np.median([_ink_rows(v)[0] for c in "acemnorsuz" for v in harmonized.variants(c)]))
    assert harmonized.report.marks_placed == 4
    assert _ink_rows(harmonized.variants(":")[0])[1] == pytest.approx(0.0, abs=0.04)  # lowest dot on the line
    assert _ink_rows(harmonized.variants("!")[0])[1] == pytest.approx(0.0, abs=0.04)
    top, bottom = _ink_rows(harmonized.variants("-")[0])
    assert (top - bottom) / 2 == pytest.approx(0.5 * body, abs=0.04)  # centred at half the letter height
    assert _ink_rows(harmonized.variants(",")[0])[1] > 0.2  # comma tail below the line


def test_harmonize_calibrates_line_glyph_scale():
    lib = make_library(chars="acemnorsuz", variants=2)
    for ch in "acemnorsuz":
        v = lib.variants(ch)[0]
        lib.add(GlyphVariant(f"line_{ch}", ch, v.alpha, v.baseline, v.x_height * 0.8, "line"))  # x-height underestimated
    harmonized = lib.harmonized()
    assert harmonized.report.source_scale["line"] == pytest.approx(1.25, abs=0.06)
    line_a = next(v for v in harmonized.variants("a") if v.id == "line_a")
    sheet_a = next(v for v in harmonized.variants("a") if v.id == "a_0")
    assert line_a.x_height == pytest.approx(sheet_a.x_height, rel=0.06)


def test_harmonize_normalizes_stroke_width():
    lib = make_library(chars="acemnorsuz", variants=2)
    v = lib.variants("o")[0]
    thick = cv2.dilate(v.alpha, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    lib.add(GlyphVariant("thick_o", "o", thick, v.baseline, v.x_height))
    harmonized = lib.harmonized(stroke_strength=1.0)
    target = harmonized.report.stroke_width * v.x_height
    fixed = next(g for g in harmonized.variants("o") if g.id == "thick_o")
    assert abs(stroke_width(fixed.alpha) - target) < abs(stroke_width(thick) - target) * 0.6


def test_document_parser():
    doc = parse_document(
        "# Tytuł\n\nAkapit z $x^2$ wzorem\ni kontynuacją.\n\n- punkt\n  - podpunkt\n1. numer\n\n"
        "$$\n\\frac{a}{b}\n$$\n\n---\n\\newpage\n$$\\sqrt{2}$$\nkoniec\\\nnowa linia\n"
    )
    kinds = [b.kind for b in doc.blocks]
    assert kinds == ["heading", "paragraph", "list_item", "list_item", "list_item", "math_block", "rule",
                     "page_break", "math_block", "paragraph"]
    assert doc.blocks[1].inlines[1].kind == "math" and doc.blocks[1].inlines[1].value == "x^2"
    assert doc.blocks[3].level == 1 and doc.blocks[4].marker == "1."
    assert doc.blocks[5].latex == "\\frac{a}{b}"
    assert doc.blocks[-1].hard_breaks
    assert parse_inlines("koszt \\$5 i $y$")[0].value == "koszt $5 i "


def test_page_geometry_sizes():
    a4 = PageGeometry.from_settings(PageSettings(dpi=100))
    assert (a4.width_px, a4.height_px) == (827, 1169)
    a5 = PageGeometry.from_settings(PageSettings(size="A5", dpi=100, margin_left_mm=10, margin_right_mm=10))
    assert a5.width_px == 583
    grid = PageGeometry.from_settings(PageSettings(paper="grid", dpi=100))
    assert abs(grid.line_pitch % grid.grid_px) < 1e-6


LONG_NOTE = "\n\n".join(
    ["# Notatki z wykładu"] + [f"Akapit numer {i}. " + "Zażółć gęślą jaźń, to jest przykładowy tekst notatki. " * 4
                               for i in range(14)]
)


@pytest.mark.parametrize("paper", ["white", "lined", "grid"])
def test_multipage_layout_and_render(backend, paper):
    cfg = GenerationConfig()
    cfg.page.paper = paper
    cfg.page.dpi = 100
    composer = NoteComposer(backend, cfg)
    doc = composer.compose(LONG_NOTE)
    assert len(doc.pages) >= 2
    geometry = doc.geometry
    for page in doc.pages:
        for line in page.lines:
            assert geometry.first_baseline - 1 <= line.baseline_y <= geometry.content_bottom + 1
            if geometry.snap_to_lines:  # baselines lie on ruled lines
                slot = (line.baseline_y - geometry.first_baseline) / geometry.line_pitch
                assert abs(slot - round(slot)) < 1e-6
            right = max(p.x + p.token.ink.width for p in line.tokens)
            assert right <= geometry.content_right + geometry.px_per_mm * 2
    img = composer.render_page(doc, 0)
    assert img.size == (geometry.width_px, geometry.height_px)
    assert np.asarray(img).min() < 120  # ink present


def test_manual_page_break_and_regeneration(backend):
    cfg = GenerationConfig()
    cfg.page.dpi = 100
    composer = NoteComposer(backend, cfg)
    doc = composer.compose("Pierwsza strona.\n\n\\newpage\n\nDruga strona z tekstem.")
    assert len(doc.pages) == 2
    before = [p.token.ink.alpha.copy() for p in doc.pages[1].lines[0].tokens]
    other_before = doc.pages[0].lines[0].tokens[0].token.ink.alpha.copy()
    composer.regenerate_line(doc, 1, 0)
    after = [p.token.ink.alpha for p in doc.pages[1].lines[0].tokens]
    assert any(a.shape != b.shape or not np.array_equal(a, b) for a, b in zip(before, after))
    assert np.array_equal(doc.pages[0].lines[0].tokens[0].token.ink.alpha, other_before)
    composer.regenerate_page(doc, 0)
    with pytest.raises(GenerationError):
        composer.regenerate_line(doc, 5, 0)


def test_empty_document_rejected(backend):
    with pytest.raises(GenerationError):
        NoteComposer(backend, GenerationConfig()).compose("   \n  ")


def test_png_export(tmp_path):
    img = Image.new("RGB", (200, 300), "white")
    path = export_page_png(img, tmp_path / "p.png", dpi=150)
    with Image.open(path) as loaded:
        assert loaded.size == (200, 300)
        assert round(loaded.info["dpi"][0]) == 150
    paths = export_pages_png([img, img], tmp_path / "all", dpi=150)
    assert [p.name for p in paths] == ["strona_001.png", "strona_002.png"]
    assert pages_zip_bytes([img], 150)[:2] == b"PK"


def test_pdf_export(tmp_path):
    import pypdfium2 as pdfium

    pages = [Image.new("RGB", (1654, 2339), "white"), Image.new("RGB", (1654, 2339), (250, 250, 240))]
    path = export_pdf(pages, tmp_path / "notatki.pdf", dpi=200, title="Zażółć")
    doc = pdfium.PdfDocument(str(path))
    assert len(doc) == 2
    w_mm = doc[0].get_size()[0] / 72 * 25.4
    assert abs(w_mm - 210) < 0.5  # A4 width preserved
    assert doc.get_metadata_dict()["Title"] == "Zażółć"
    assert doc[1].render(scale=200 / 72).to_pil().convert("RGB").getpixel((5, 5)) == (250, 250, 240)  # lossless
    doc.close()
    assert pdf_bytes(pages[:1], 200, lossless=False)[:4] == b"%PDF"


def test_full_page_to_pdf(backend, tmp_path):
    cfg = GenerationConfig()
    cfg.page.dpi = 100
    composer = NoteComposer(backend, cfg)
    doc = composer.compose(LONG_NOTE)
    images = [composer.render_page(doc, i) for i in range(len(doc.pages))]
    data = pdf_bytes(images, cfg.page.dpi)
    assert data.startswith(b"%PDF") and len(data) > 10_000
