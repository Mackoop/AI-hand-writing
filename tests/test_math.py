"""LaTeX subset parser and math layout tests."""

from __future__ import annotations

import numpy as np
import pytest

from handwriting.core.config import GenerationConfig
from handwriting.core.errors import LatexParseError
from handwriting.generation.composer import NoteComposer
from handwriting.generation.glyph_composer import ComposeOptions, GlyphComposer
from handwriting.math import parser as P
from handwriting.math.renderer import MathRenderer, parse_latex
from handwriting.math.symbols import supported_commands
from handwriting.models.glyph_backend import GlyphBackend

from .conftest import make_library

EXAMPLES = [
    r"\frac{x+1}{2}",
    r"\int_0^1 x^2\,dx",
    r"\sum_{n=1}^{\infty}\frac{1}{n^2}",
    r"\sqrt{x^2+y^2}",
    r"\lim_{x \to 0} \frac{\sin x}{x} = 1",
    r"\left( \frac{a}{b} \right)^2 \leq \alpha + \beta",
    r"\sqrt[3]{8} = 2, \quad \binom{n}{k}",
    r"\vec{v} \cdot \overline{w} \neq \hat{x}",
    r"f'(x) = \text{pochodna}",
    r"\{1, 2\} \subset A",
]


def test_parser_structure():
    tree = parse_latex(r"\frac{x+1}{2}")
    frac = tree.items[0]
    assert isinstance(frac, P.Frac)
    assert [type(i).__name__ for i in frac.num.items] == ["Sym", "Sym", "Sym"]
    assert frac.num.items[1].cls == "bin"
    tree = parse_latex(r"\int_0^1 x^2\,dx")
    scripts = tree.items[0]
    assert isinstance(scripts, P.Scripts) and isinstance(scripts.base, P.BigOp)
    assert scripts.sub.char == "0" and scripts.sup.char == "1"
    assert isinstance(tree.items[2], P.Space)
    tree = parse_latex(r"\sum_{n=1}^{\infty}")
    assert tree.items[0].base.limits and tree.items[0].sup.items[0].char == "∞"
    tree = parse_latex(r"\sqrt[3]{x}")
    assert isinstance(tree.items[0], P.Sqrt) and tree.items[0].index is not None
    tree = parse_latex(r"\left( a \right]")
    assert isinstance(tree.items[0], P.Delimited) and tree.items[0].right == "]"
    tree = parse_latex(r"\lim_{x \to 0}")
    assert tree.items[0].base.function and tree.items[0].base.limits
    assert parse_latex("a-b").items[1].char == "−"  # minus sign, not hyphen
    assert parse_latex(r"\alpha\beta").items[1].char == "β"


@pytest.mark.parametrize("bad, fragment", [
    (r"\frac{1}", "argument"),
    (r"x^", "argument"),
    (r"\foo{x}", "Nieobsługiwane"),
    (r"{x", "Brak zamykającego"),
    (r"x}", "Nadmiarowy"),
    (r"x^1^2", "Podwójny"),
    (r"\left( x", "\\right"),
    ("", "Pusty"),
])
def test_parser_errors_have_positions(bad, fragment):
    with pytest.raises(LatexParseError) as err:
        parse_latex(bad)
    assert fragment in err.value.message
    assert err.value.hint and "GENERATION.md" in err.value.hint


def test_supported_commands_documented():
    commands = supported_commands()
    for name in ("frac", "sqrt", "sum", "int", "lim", "alpha", "Omega", "left", "text", "infty", "leq"):
        assert name in commands


@pytest.fixture()
def renderer(glyph_library):
    return MathRenderer(GlyphComposer(glyph_library))


@pytest.mark.parametrize("latex", EXAMPLES)
def test_render_examples(renderer, latex):
    ink = renderer.render(latex, 30, seed=1, display=True)
    assert ink.width > 30 and ink.height > 20
    assert 0 < ink.baseline < ink.height


def test_layout_is_two_dimensional(renderer):
    inline = renderer.render("x+1", 30, seed=1)
    frac = renderer.render(r"\frac{x+1}{2}", 30, seed=1, display=True)
    assert frac.height > inline.height * 1.6  # numerator above denominator
    assert frac.width < inline.width * 1.4  # not a flat sequence "x+1/2"
    sup = renderer.render("x^2", 30, seed=1)
    x = renderer.render("x", 30, seed=1)
    assert sup.ascent > x.ascent + 5  # exponent raised
    sub = renderer.render("x_2", 30, seed=1)
    assert sub.descent > x.descent + 5  # index lowered
    display_sum = renderer.render(r"\sum_{n=1}^{N} n", 30, seed=1, display=True)
    inline_sum = renderer.render(r"\sum_{n=1}^{N} n", 30, seed=1, display=False)
    assert display_sum.height > inline_sum.height  # limits above/below in display style


def test_render_is_deterministic_and_warns(renderer):
    a = renderer.render(r"\int_0^1 x\,dx", 30, seed=7)
    b = renderer.render(r"\int_0^1 x\,dx", 30, seed=7)
    assert (a.alpha == b.alpha).all()
    assert any("∫" in w for w in a.warnings)  # procedural symbol reported


FLAT = {"letter_spacing_jitter": 0.0, "size_jitter": 0.0, "slant_jitter_deg": 0.0, "vertical_jitter": 0.0,
        "elastic_warp": 0.0, "ink_texture": 0.0}


def test_formula_has_no_randomness_of_its_own():
    renderer = MathRenderer(GlyphComposer(make_library(variants=1), ComposeOptions(**FLAT)))
    latex = r"\int_0^1 \frac{a}{2}\,dy = \left( \frac{a}{b} \right)^2 + \sqrt{c} - \sin y"
    a = renderer.render(latex, 30, seed=1, display=True)
    b = renderer.render(latex, 30, seed=2, display=True)
    # one variant per character and every effect off: the seed changes nothing, so fraction bars,
    # radicals, delimiters and drawn symbols have no jitter of their own
    assert np.array_equal(a.alpha, b.alpha)


def test_formula_effects_keep_the_glyphs(glyph_library):
    def run(**effects):
        glyphs = GlyphComposer(glyph_library, ComposeOptions(**{**FLAT, **effects}))
        picked, pick = [], glyphs._pick

        def record(*args):
            variant = pick(*args)
            picked.append(variant.id)
            return variant

        glyphs._pick = record
        ink = MathRenderer(glyphs).render(r"\frac{a+1}{2} = \sqrt{b^2 + c^2}", 30, seed=3, display=True)
        return picked, ink

    plain_picks, plain = run()
    varied_picks, varied = run(size_jitter=0.04, slant_jitter_deg=3.0, vertical_jitter=0.03, elastic_warp=0.035,
                               letter_spacing_jitter=0.2, ink_texture=0.1)
    assert plain_picks == varied_picks  # the same variants whatever is switched on, as in text
    assert plain.alpha.shape != varied.alpha.shape or not np.array_equal(plain.alpha, varied.alpha)


def test_composer_uses_math_renderer(glyph_library):
    backend = GlyphBackend(library=glyph_library)
    backend.load_model()
    backend.load_writer_profile("t")
    cfg = GenerationConfig()
    cfg.page.dpi = 100
    renderer = MathRenderer(GlyphComposer(glyph_library))
    composer = NoteComposer(backend, cfg, renderer)
    doc = composer.compose("Wzór $a^2+b^2=c^2$ w tekście.\n\n$$\\frac{1}{2}$$\n\n$$\\foo$$")
    kinds = [line.kind for page in doc.pages for line in page.lines]
    assert "math_block" in kinds
    assert any("Nie udało się złożyć wzoru" in w for w in doc.all_warnings())


def test_punctuation_after_formula_sticks_to_it(glyph_library):
    backend = GlyphBackend(library=glyph_library)
    backend.load_model()
    backend.load_writer_profile("t")
    cfg = GenerationConfig()
    cfg.page.dpi = 100
    composer = NoteComposer(backend, cfg, MathRenderer(GlyphComposer(glyph_library)))
    doc = composer.compose("granica $g$, jeżeli $x$ oraz $n$-ty wyraz $f$.")
    placed = doc.pages[0].lines[0].tokens
    texts = [p.token.text for p in placed]
    glued = {p.token.text for p in placed if p.token.glued}
    assert glued == {",", "-ty", "."}  # no space in the source → no gap on the page
    for i, p in enumerate(placed[:-1]):
        nxt = placed[i + 1]
        assert (p.gap_after == 0) == nxt.token.glued, texts[i]
        assert abs(nxt.x - (p.x + p.token.ink.width + p.gap_after)) < 1e-6
