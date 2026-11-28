"""Composition of words from handwritten glyph variants (fallback / baseline).

Before composing, the library is harmonised (common baseline, scale and pen
width, outlier variants set aside — see
:mod:`handwriting.generation.glyph_harmonize`). For every character a random
variant is chosen (never the same variant twice in a row for the same letter),
bent slightly by a smooth elastic warp so repeated variants never look like
copies, slanted and scaled to the requested x-height in a single resampling
(strokes stay sharp even at a few pixels of x-height) and placed next to the previous glyph
using *profile kerning*: the horizontal distance between the ink of
neighbouring glyphs, measured row by row, equals the letter spacing. This
keeps spacing natural for pairs like "To" or "r." without a kerning table.

Variation is hierarchical, as in real writing: most of the size, slant and
spacing jitter is drawn once per word (one hand movement) and only a smaller
part per letter; the vertical position follows a smooth random walk along the
word instead of jumping independently for every letter.

Variant choice and variation use separate random streams, and every random
value is drawn even when its effect is switched off: switching one effect
(slant, size, spacing...) changes only that effect, never which variants are
used or how the other effects look.

Missing characters are never silently replaced: depending on the policy they
are composed from a base letter plus a drawn diacritic (Polish letters),
rendered with a regular font, drawn as a placeholder box or skipped — and a
warning is always attached to the result.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

import cv2
import numpy as np

from handwriting.core.charset import DIACRITIC_DECOMPOSITION
from handwriting.core.errors import GenerationError
from handwriting.core.ink import InkImage, paste_max
from handwriting.generation.font_fallback import render_char
from handwriting.generation.glyph_harmonize import ESTIMATED_SOURCES
from handwriting.generation.glyph_library import GlyphLibrary, GlyphVariant
from handwriting.generation.strokes import bezier, draw_strokes, estimate_stroke_width, jitter_path
from handwriting.utils.arrays import sliding_max, sliding_min
from handwriting.utils.images import alpha_bbox

log = logging.getLogger(__name__)

INK_THRESHOLD = 60
WORD_SHARE = 0.75  # part of the size/slant/spacing jitter shared by all letters of a word...
LETTER_SHARE = 0.6  # ...and the part drawn for every letter
VERTICAL_RHO = 0.65  # correlation of the vertical offsets of neighbouring letters
# Glyphs cut automatically from lines are drawn less often when the character has
# enough worksheet/manual variants: they are less reliable and often carry joining strokes.
ESTIMATED_WEIGHT = 0.5


@dataclass
class ComposeOptions:
    """Parameters of glyph composition (relative values are × x-height)."""

    letter_spacing: float = 0.14
    letter_spacing_jitter: float = 0.12
    size_jitter: float = 0.02
    slant_jitter_deg: float = 0.5
    base_slant_deg: float = 0.0
    vertical_jitter: float = 0.024
    missing_policy: str = "font"  # font | placeholder | skip | error
    compose_diacritics: bool = True
    fallback_font: str | None = None
    harmonize: bool = True
    stroke_normalization: float = 0.8
    elastic_warp: float = 0.0  # off by default, like variation.warp_on
    ink_texture: float = 0.1


def clipped_normal(rng: np.random.Generator, sigma: float, limit: float = 2.5) -> float:
    """Normal value clipped to ±``limit`` σ; always draws from ``rng`` (also for σ = 0)."""
    return float(np.clip(rng.standard_normal(), -limit, limit)) * max(sigma, 0.0)


def child_rng(rng: np.random.Generator) -> np.random.Generator:
    return np.random.default_rng(int(rng.integers(2**63)))


@dataclass(frozen=True)
class WordStyle:
    """Random offsets shared by all letters of one word."""

    size: float = 0.0
    slant_deg: float = 0.0
    spacing: float = 0.0

    @classmethod
    def sample(cls, opts: ComposeOptions, rng: np.random.Generator) -> "WordStyle":
        return cls(clipped_normal(rng, opts.size_jitter * WORD_SHARE),
                   clipped_normal(rng, opts.slant_jitter_deg * WORD_SHARE),
                   clipped_normal(rng, opts.letter_spacing_jitter * WORD_SHARE))


def ink_texture(alpha: np.ndarray, x_height: float, strength: float, rng: np.random.Generator) -> np.ndarray:
    """Uneven ink density: a smooth random field lightens parts of the stroke a little."""
    if strength <= 0 or alpha.size == 0:
        return alpha
    h, w = alpha.shape
    cell = max(3.0, 0.5 * x_height)
    grid = rng.random((int(h / cell) + 2, int(w / cell) + 2)).astype(np.float32)
    field = np.clip(cv2.resize(grid, (w, h), interpolation=cv2.INTER_CUBIC), 0.0, 1.0)
    return (alpha.astype(np.float32) * (1.0 - strength * field)).astype(np.uint8)


class GlyphComposer:
    """Builds word images from a :class:`GlyphLibrary`."""

    def __init__(self, library: GlyphLibrary, options: ComposeOptions | None = None) -> None:
        self.options = options or ComposeOptions()
        self.library = library.harmonized(self.options.stroke_normalization) if self.options.harmonize else library

    # ------------------------------------------------------------ single glyph
    def _pick(self, variants: list[GlyphVariant], rng: np.random.Generator, last_id: str | None) -> GlyphVariant:
        pool = [v for v in variants if v.id != last_id] if len(variants) > 1 else variants
        estimated = [v.source in ESTIMATED_SOURCES for v in pool]
        if len(pool) - sum(estimated) < 2 or not any(estimated):
            return pool[int(rng.integers(len(pool)))]
        weights = np.array([ESTIMATED_WEIGHT if e else 1.0 for e in estimated])
        return pool[int(rng.choice(len(pool), p=weights / weights.sum()))]

    def _vary(self, ink: InkImage, x_height: float, rng: np.random.Generator,
              word: WordStyle | None = None, dy: float = 0.0) -> InkImage:
        """Scale to ``x_height`` with this letter's size, slant and shape variation.

        ``dy`` moves the letter below its (whole-pixel) baseline by a fraction
        of a pixel, inside the same resampling.
        """
        opts = self.options
        share = LETTER_SHARE if word is not None else 1.0
        word = word or WordStyle()
        size = word.size + clipped_normal(rng, opts.size_jitter * share)
        slant = opts.base_slant_deg + word.slant_deg + clipped_normal(rng, opts.slant_jitter_deg * share)
        warp_rng, texture_rng = child_rng(rng), child_rng(rng)
        scale = x_height / max(ink.x_height, 1e-3) * (1.0 + size)
        out = ink.transformed(scale, math.tan(math.radians(slant)), opts.elastic_warp, warp_rng, shift_y=dy)
        out.alpha = ink_texture(out.alpha, x_height, opts.ink_texture, texture_rng)
        out.x_height = x_height
        return out

    def glyph(self, char: str, x_height: float, rng: np.random.Generator, last_ids: dict[str, str],
              word: WordStyle | None = None, dy: float = 0.0,
              jitter: np.random.Generator | None = None) -> tuple[InkImage | None, list[str]]:
        """Return the ink for one character (or ``None`` when skipped) and warnings.

        ``rng`` chooses the variant and ``jitter`` (default: ``rng``) varies it.
        ``word`` carries the offsets shared by the letters of one word; without
        it (e.g. symbols of a formula) all jitter is drawn for this glyph alone.
        """
        jitter = rng if jitter is None else jitter
        variants = self.library.variants(char)
        if variants:
            variant = self._pick(variants, rng, last_ids.get(char))
            last_ids[char] = variant.id
            return self._vary(variant.ink(), x_height, jitter, word, dy), []
        return self._missing(char, x_height, rng, last_ids, word, dy, jitter)

    def _missing(self, char: str, x_height: float, rng: np.random.Generator, last_ids: dict[str, str],
                 word: WordStyle | None = None, dy: float = 0.0,
                 jitter: np.random.Generator | None = None) -> tuple[InkImage | None, list[str]]:
        opts = self.options
        jitter = rng if jitter is None else jitter
        if opts.compose_diacritics and char in DIACRITIC_DECOMPOSITION:
            base_char, mark = DIACRITIC_DECOMPOSITION[char]
            base_variants = self.library.variants(base_char)
            if base_variants:
                variant = self._pick(base_variants, rng, last_ids.get(base_char))
                last_ids[base_char] = variant.id
                base = self._vary(variant.ink(), x_height, jitter, word, dy)
                composed = add_diacritic(base, mark, jitter, uppercase=char.isupper())
                return composed, [f"Brak glifu „{char}” — złożono z „{base_char}” i dorysowanego znaku diakrytycznego."]
        policy = opts.missing_policy
        if policy == "error":
            raise GenerationError(f"Brak odręcznego glifu dla znaku „{char}”.",
                                  hint="Uzupełnij bibliotekę znaków (arkusz pisma) albo zmień politykę brakujących znaków.")
        if policy == "skip":
            return None, [f"Brak glifu „{char}” — znak pominięto."]
        if policy == "placeholder":
            return placeholder_box(x_height, jitter), [f"Brak glifu „{char}” — wstawiono pusty prostokąt."]
        ink = render_char(char, x_height, opts.fallback_font)
        return ink, [f"Brak glifu „{char}” — użyto zwykłej czcionki (to NIE jest pismo odręczne)."]

    # -------------------------------------------------------------------- word
    def compose_word(self, word: str, x_height: float, rng: np.random.Generator) -> InkImage:
        """Compose a word (no spaces) into a single :class:`InkImage`."""
        opts = self.options
        warnings: list[str] = []
        last_ids: dict[str, str] = {}
        placements: list[tuple[InkImage, int, float]] = []  # ink, x, top relative to baseline
        above = int(math.ceil(5 * x_height))
        below = int(math.ceil(4 * x_height))
        right_profile = np.full(above + below, -np.inf)
        dilate = max(1, int(round(0.18 * x_height)))
        picks, jitter = child_rng(rng), child_rng(rng)
        style = WordStyle.sample(opts, jitter)
        sigma_y = opts.vertical_jitter * x_height
        dy = clipped_normal(jitter, sigma_y)
        for i, char in enumerate(word):
            if i:  # smooth random walk of the vertical position along the word
                dy = VERTICAL_RHO * dy + math.sqrt(1.0 - VERTICAL_RHO**2) * clipped_normal(jitter, sigma_y)
            spacing = style.spacing + clipped_normal(jitter, opts.letter_spacing_jitter * LETTER_SHARE)
            ink, char_warnings = self.glyph(char, x_height, picks, last_ids, style, dy, child_rng(jitter))
            warnings.extend(char_warnings)
            if ink is None or ink.width == 0:
                continue
            top_rel = -ink.baseline  # the vertical offset is already inside the ink (sub-pixel)
            gap = opts.letter_spacing * x_height * (1.0 + spacing)
            x = self._kerned_x(ink, top_rel, right_profile, gap, above, dilate)
            placements.append((ink, x, top_rel))
            self._update_profile(ink, x, top_rel, right_profile, above)
        if not placements:
            blank = InkImage.blank(int(x_height), int(3 * x_height), 2 * x_height, x_height)
            blank.warnings = list(dict.fromkeys(warnings))
            return blank
        return _assemble(placements, x_height, warnings)

    @staticmethod
    def _rows(ink: InkImage) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        mask = ink.alpha > INK_THRESHOLD
        has = mask.any(axis=1)
        left = np.where(has, mask.argmax(axis=1), np.inf).astype(np.float64)
        right = np.where(has, ink.width - 1 - mask[:, ::-1].argmax(axis=1), -np.inf).astype(np.float64)
        return has, left, right

    def _kerned_x(self, ink: InkImage, top_rel: float, profile: np.ndarray, gap: float,
                  above: int, dilate: int) -> int:
        has, left, _ = self._rows(ink)
        if not has.any():
            finite = profile[np.isfinite(profile)]
            return int(round(finite.max() + gap)) if finite.size else 0
        size = 2 * dilate + 1
        left_d = sliding_min(np.where(np.isfinite(left), left, 1e9), size)
        prof_d = sliding_max(np.where(np.isfinite(profile), profile, -1e9), size)
        rows = np.arange(ink.height) + int(round(top_rel)) + above
        valid = (rows >= 0) & (rows < profile.size)
        finite_prev = np.isfinite(profile)
        if not finite_prev.any():
            return 0
        prev = np.full(ink.height, -1e9)
        prev[valid] = prof_d[rows[valid]]
        overlap = (prev > -1e8) & (left_d < 1e8)
        if overlap.any():
            return int(math.ceil(np.max(prev[overlap] - left_d[overlap]) + gap))
        leftmost = float(np.min(left[np.isfinite(left)]))
        return int(math.ceil(profile[finite_prev].max() - leftmost + 0.6 * gap))

    def _update_profile(self, ink: InkImage, x: int, top_rel: float, profile: np.ndarray, above: int) -> None:
        has, _, right = self._rows(ink)
        rows = np.arange(ink.height) + int(round(top_rel)) + above
        valid = has & (rows >= 0) & (rows < profile.size)
        np.maximum.at(profile, rows[valid], right[valid] + x)


def _assemble(placements: list[tuple[InkImage, int, float]], x_height: float, warnings: list[str]) -> InkImage:
    min_x = min(x for _, x, _ in placements)
    top = min(t for _, _, t in placements)
    bottom = max(t + ink.height for ink, _, t in placements)
    width = max(x + ink.width for ink, x, _ in placements) - min_x
    baseline = -top
    canvas = np.zeros((int(math.ceil(bottom - top)) + 1, int(width) + 1), np.uint8)
    for ink, x, t in placements:
        paste_max(canvas, ink.alpha, int(x - min_x), int(round(t - top)))
    result = InkImage(canvas, float(baseline), float(x_height)).trimmed(pad=1)
    result.warnings = list(dict.fromkeys(warnings))
    return result


# ------------------------------------------------------------------ diacritics


def add_diacritic(base: InkImage, mark: str, rng: np.random.Generator, uppercase: bool = False) -> InkImage:
    """Draw a Polish diacritic (``acute``, ``dot``, ``ogonek``, ``stroke``) onto a base letter."""
    xh = base.x_height
    pad_top, pad_bottom, pad_side = int(0.9 * xh) + 2, int(0.7 * xh) + 2, int(0.4 * xh) + 2
    ink = base.padded(pad_side, pad_top, pad_side, pad_bottom)
    box = alpha_bbox(ink.alpha, INK_THRESHOLD)
    if box is None:
        return ink
    x0, y0, x1, y1 = box
    b = ink.baseline
    width = estimate_stroke_width(base.alpha) * float(rng.uniform(0.9, 1.1))
    cx = (x0 + x1) / 2.0
    top = y0 if uppercase else min(b - xh, y0 + 0.0)
    paths: list[list[tuple[float, float]]] = []
    if mark == "acute":
        paths.append([(cx - 0.02 * xh, top - 0.2 * xh), (cx + 0.3 * xh, top - 0.62 * xh)])
    elif mark == "dot":
        paths.append([(cx + 0.02 * xh, top - 0.38 * xh)])
        width = max(width * 1.5, 0.2 * xh)
    elif mark == "ogonek":
        paths.append(bezier((x1 - 0.18 * xh, b - 0.04 * xh), (x1 - 0.02 * xh, b + 0.25 * xh),
                            (x1 - 0.5 * xh, b + 0.42 * xh), (x1 - 0.02 * xh, b + 0.5 * xh)))
    elif mark == "stroke":
        mask = ink.alpha > INK_THRESHOLD
        upper = mask[int(y0): int(max(y0 + 1, b - 0.2 * xh))]
        cols = np.flatnonzero(upper.any(axis=0)) if upper.size else np.array([])
        stem_x = float(np.median(cols)) if cols.size else cx
        if uppercase:
            stem_x = float(cols.min() + 0.15 * xh) if cols.size else x0
            mid = b - 0.5 * (b - y0)
        else:
            mid = b - 0.95 * xh
        paths.append([(stem_x - 0.33 * xh, mid + 0.2 * xh), (stem_x + 0.33 * xh, mid - 0.2 * xh)])
    paths = [jitter_path(p, 0.02 * xh, rng) for p in paths]
    draw_strokes(ink.alpha, paths, width, rng)
    out = ink.trimmed(pad=1)
    out.meta["composed_diacritic"] = mark
    return out


def placeholder_box(x_height: float, rng: np.random.Generator) -> InkImage:
    """A drawn rectangle marking a missing character."""
    w, h = 0.6 * x_height, x_height
    pad = 0.2 * x_height
    size = (int(math.ceil(h + 2 * pad)) + 1, int(math.ceil(w + 2 * pad)) + 1)
    canvas = np.zeros(size, np.uint8)
    pts = [(pad, pad), (pad + w, pad), (pad + w, pad + h), (pad, pad + h), (pad, pad)]
    draw_strokes(canvas, [jitter_path(pts, 0.02 * x_height, rng)], max(1.0, 0.08 * x_height), rng)
    return InkImage(canvas, pad + h, x_height, meta={"placeholder": True})
