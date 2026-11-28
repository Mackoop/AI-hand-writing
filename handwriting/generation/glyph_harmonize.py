"""Harmonisation of a glyph library before words are composed from it.

Glyphs of one profile come from different sources: worksheet cells, glyphs cut
automatically from transcribed lines, manual uploads. Their metrics are not
equally reliable, and letters written into separate worksheet cells do not
line up like letters of one word. Before composing, an in-memory copy of the
library is cleaned up so that neighbouring letters look written in one go:

* **baselines are re-anchored**: letters and digits without descenders get
  the bottom of their ink on the baseline (worksheet glyphs often float a
  little above or below the printed guide);
* **punctuation and operators are placed by typographic rules**: in a
  worksheet cell a colon or a dot can land anywhere (a colon floating half
  a letter above the line looks like two stray dots). Dots and marks ending
  on the line (``. : ! ? …``) get their lowest ink on the baseline, commas
  reach a little below it, and dashes and operators (``- · + = < > →``...)
  are centred at half the height of the letters;
* **sources are calibrated**: the x-height of glyphs cut from lines is
  estimated from the ink, the one of worksheet glyphs is the printed guide,
  so the two differ in scale. Each source is rescaled so that the median ink
  height of its x-height letters (a, c, e, m, n...) matches the most trusted
  source;
* **outlier variants are set aside**: a variant whose shape differs strongly
  from the other variants of the same character, or (for glyphs cut
  automatically) whose position relative to the baseline disagrees with the
  trusted variants, is not used. At least one variant of every character is
  always kept;
* **x-height letters are brought to a common size**: halfway (in log scale)
  towards the median, so a consistently small "a" stays a little small but
  no longer looks like it came from another page;
* **stroke width is normalised** towards the profile median, so all letters
  look written with the same pen.

Nothing changes on disk: the result is a new library plus a report.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field, replace

import cv2
import numpy as np

from handwriting.core.charset import (
    DESCENDER_CHARS,
    DIACRITIC_DECOMPOSITION,
    DIGITS,
    EXTRA_LATIN_LOWER,
    EXTRA_LATIN_UPPER,
    POLISH_LOWER,
    POLISH_UPPER,
)
from handwriting.generation.glyph_library import GlyphLibrary, GlyphVariant

log = logging.getLogger(__name__)

INK_THRESHOLD = 60
# Sources whose baseline/x-height were estimated from the ink, not measured on a guide.
ESTIMATED_SOURCES = frozenset({"line"})
# Letters and digits whose ink sits on the baseline.
BASELINE_CHARS = frozenset(POLISH_LOWER + POLISH_UPPER + EXTRA_LATIN_LOWER + EXTRA_LATIN_UPPER + DIGITS) - DESCENDER_CHARS
# Letters drawn only within the x-height band.
X_HEIGHT_CHARS = frozenset("acemnorsuvwxz")

# Punctuation and operators are placed by rule, wherever they were written in the cell.
BASELINE_MARKS = frozenset(".:!?…")  # the lowest dot stands on the baseline
COMMA_MARKS = frozenset(",;")  # the comma tail reaches below the baseline
MID_MARKS = frozenset("-‐–—·•+=−×÷±∓<>≤≥≈≠≡∼~→←↔⇒⇐⇔")  # centred at half the letter height
COMMA_DEPTH = 0.35  # comma tail below the baseline (× height of the letters)

REANCHOR_LIMIT = 0.35  # max |ink bottom − baseline| (× x-height) fixed by re-anchoring
METRIC_TOLERANCE = 0.35  # max top/bottom difference (× x-height) from trusted variants
DESCENDER_TOLERANCE = 0.25  # a descender letter (ę, p, y...) missing its descender is mislabelled
WIDTH_TOLERANCE = 0.6  # max |log(width ratio)| from trusted variants
SHAPE_RATIO = 1.75  # shape outlier: distance above ratio × typical distance of the character...
SHAPE_MARGIN = 0.02  # ...and at least this much above it (fraction of the comparison frame)
SIZE_PULL = 0.5  # how far x-height letters are pulled towards the common size (log scale)
SIZE_LIMITS = (0.85, 1.18)
SOURCE_SCALE_LIMITS = (0.6, 1.6)
MIN_CALIBRATION_SAMPLES = 5
MIN_STROKE_CHANGE = 0.25  # px at the glyph's own resolution
_FRAME = 48


@dataclass(frozen=True)
class _Metrics:
    top: float  # ink above the baseline (× x-height)
    bottom: float  # ink below the baseline (× x-height; negative = floats above it)
    width: float  # ink width (× x-height)


@dataclass
class HarmonizeReport:
    """What :func:`harmonize` changed."""

    rejected: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # char → [(variant id, reason)]
    reanchored: int = 0
    marks_placed: int = 0  # punctuation/operators moved to their typographic position
    source_scale: dict[str, float] = field(default_factory=dict)
    size_factors: dict[str, float] = field(default_factory=dict)
    stroke_width: float = 0.0  # target pen width (× x-height)
    stroke_adjusted: int = 0

    @property
    def rejected_count(self) -> int:
        return sum(len(v) for v in self.rejected.values())


def _metrics(v: GlyphVariant) -> _Metrics | None:
    ys, xs = np.nonzero(v.alpha > INK_THRESHOLD)
    if ys.size == 0 or v.x_height <= 0:
        return None
    xh = v.x_height
    return _Metrics((v.baseline - ys.min()) / xh, (ys.max() + 1 - v.baseline) / xh, (xs.max() - xs.min() + 1) / xh)


# ------------------------------------------------------------------ stroke width


def stroke_width(alpha: np.ndarray) -> float:
    """Pen width in pixels: twice the median distance-to-edge along the stroke centre.

    Unlike ``2·area/perimeter`` it does not depend on the stroke length, so
    short strokes and dots (i, j, punctuation) measure like long ones.
    """
    if alpha.size == 0:
        return 0.0
    big = cv2.resize(alpha, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    mask = (big > 127).astype(np.uint8)
    if int(mask.sum()) < 8:
        return 0.0
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    ridge = (dist >= cv2.dilate(dist, np.ones((3, 3), np.uint8))) & (mask > 0)
    values = dist[ridge]
    if values.size == 0:
        return 0.0
    return max(0.5, (2.0 * float(np.median(values)) - 1.0) / 2.0)


def adjust_stroke(alpha: np.ndarray, delta: float, supersample: int = 4) -> tuple[np.ndarray, int]:
    """Thicken (``delta`` > 0) or thin the ink by ``delta`` px of total stroke width.

    Returns the new alpha (padded so thickened ink is not clipped) and the pad
    added on each side.
    """
    radius = int(round(abs(delta) * supersample / 2))
    if radius == 0:
        return alpha, 0
    pad = int(math.ceil(abs(delta) / 2)) + 1
    src = np.pad(alpha, pad)
    h, w = src.shape
    big = cv2.resize(src, (w * supersample, h * supersample), interpolation=cv2.INTER_LINEAR)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
    big = cv2.dilate(big, kernel) if delta > 0 else cv2.erode(big, kernel)
    return cv2.resize(big, (w, h), interpolation=cv2.INTER_AREA), pad


# ------------------------------------------------------------------ shape outliers


def _shape_frame(alpha: np.ndarray) -> tuple[np.ndarray, np.ndarray, float] | None:
    ys, xs = np.nonzero(alpha > INK_THRESHOLD)
    if ys.size == 0:
        return None
    crop = alpha[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
    h, w = crop.shape
    s = (_FRAME - 8) / max(h, w)
    small = cv2.resize(crop, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    frame = np.zeros((_FRAME, _FRAME), np.uint8)
    y0, x0 = (_FRAME - small.shape[0]) // 2, (_FRAME - small.shape[1]) // 2
    frame[y0: y0 + small.shape[0], x0: x0 + small.shape[1]] = small > 90
    if not frame.any():
        frame[y0: y0 + small.shape[0], x0: x0 + small.shape[1]] = small > 0
    dist = cv2.distanceTransform(1 - frame, cv2.DIST_L2, 3)
    return frame.astype(bool), dist, h / max(w, 1)


def _shape_scores(variants: list[GlyphVariant]) -> np.ndarray:
    """Median chamfer distance of each variant to the others (size-normalised shapes)."""
    frames = [_shape_frame(v.alpha) for v in variants]
    n = len(frames)
    d = np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            a, b = frames[i], frames[j]
            if a is None or b is None:
                d[i, j] = d[j, i] = 1.0
                continue
            chamfer = 0.5 * (float(b[1][a[0]].mean()) + float(a[1][b[0]].mean())) / _FRAME
            d[i, j] = d[j, i] = chamfer + 0.05 * abs(math.log(a[2] / b[2]))
    return np.array([np.median(np.delete(d[i], i)) for i in range(n)])


def _outliers(variants: list[GlyphVariant]) -> dict[str, str]:
    """Variant id → reason, for variants that should not be used."""
    metrics = [_metrics(v) for v in variants]
    reasons = {v.id: "pusty obraz" for v, m in zip(variants, metrics) if m is None}
    scores = _shape_scores(variants) if len(variants) >= 3 else np.zeros(len(variants))
    if len(variants) >= 3:
        typical = float(np.median(scores))
        for v, s in zip(variants, scores):
            if s > SHAPE_RATIO * typical and s - typical > SHAPE_MARGIN:
                reasons.setdefault(v.id, "kształt wyraźnie inny niż pozostałe warianty")
    trusted = [m for v, m in zip(variants, metrics) if m is not None and v.source not in ESTIMATED_SOURCES]
    pool = trusted or ([m for m in metrics if m is not None] if len(variants) >= 3 else [])
    if pool:
        top = float(np.median([m.top for m in pool]))
        bottom = float(np.median([m.bottom for m in pool]))
        width = float(np.median([m.width for m in pool]))
        for v, m in zip(variants, metrics):
            if m is None or v.source not in ESTIMATED_SOURCES:
                continue
            if v.char in DESCENDER_CHARS and m.bottom < bottom - DESCENDER_TOLERANCE:
                reasons.setdefault(v.id, "brak części pod linią bazową (np. ogonka), którą mają pozostałe warianty")
            elif abs(m.top - top) > METRIC_TOLERANCE or abs(m.bottom - bottom) > METRIC_TOLERANCE:
                reasons.setdefault(v.id, "położenie względem linii bazowej inne niż w pozostałych wariantach")
            elif abs(math.log(max(m.width, 1e-3) / max(width, 1e-3))) > WIDTH_TOLERANCE:
                reasons.setdefault(v.id, "szerokość inna niż w pozostałych wariantach")
    if len(reasons) >= len(variants):  # always keep one variant, preferably a trusted one
        best = min(range(len(variants)), key=lambda i: (metrics[i] is None, variants[i].source in ESTIMATED_SOURCES,
                                                       float(scores[i])))
        reasons.pop(variants[best].id, None)
    return reasons


# ------------------------------------------------------------------ metrics


def _reanchor(v: GlyphVariant) -> GlyphVariant:
    if v.char not in BASELINE_CHARS:
        return v
    m = _metrics(v)
    if m is None or abs(m.bottom) > REANCHOR_LIMIT or abs(m.bottom) * v.x_height < 0.5:
        return v
    return replace(v, baseline=v.baseline + m.bottom * v.x_height)


def _letter_height(variants: dict[str, list[GlyphVariant]]) -> float:
    """Median ink height of x-height letters (a, n, o...) × x-height: how tall letters really are."""
    tops = [m.top for c, vs in variants.items() if c in X_HEIGHT_CHARS for v in vs if (m := _metrics(v)) is not None]
    return float(np.median(tops)) if len(tops) >= 3 else 1.0


def _place_mark(v: GlyphVariant, letter_height: float) -> GlyphVariant:
    """Move punctuation/operators to their typographic height (see ``*_MARKS``)."""
    m = _metrics(v)
    if m is None:
        return v
    if v.char in BASELINE_MARKS:
        shift = m.bottom
    elif v.char in COMMA_MARKS:
        shift = m.bottom - COMMA_DEPTH * letter_height
    elif v.char in MID_MARKS:
        shift = (m.bottom - m.top) / 2 + 0.5 * letter_height
    else:
        return v
    if abs(shift) * v.x_height < 0.5:
        return v
    return replace(v, baseline=v.baseline + shift * v.x_height)


def _ink_heights(variants: dict[str, list[GlyphVariant]], key) -> dict[str, list[float]]:
    heights: dict[str, list[float]] = {}
    for char, vs in variants.items():
        if char not in X_HEIGHT_CHARS:
            continue
        for v in vs:
            m = _metrics(v)
            if m is not None:
                heights.setdefault(key(v), []).append(m.top + m.bottom)
    return heights


def _source_scales(variants: dict[str, list[GlyphVariant]]) -> dict[str, float]:
    heights = _ink_heights(variants, lambda v: v.source)
    medians = {s: float(np.median(h)) for s, h in heights.items() if len(h) >= MIN_CALIBRATION_SAMPLES}
    if len(medians) < 2:
        return {}
    trusted = [s for s in medians if s not in ESTIMATED_SOURCES] or list(medians)
    ref = medians[max(trusted, key=lambda s: len(heights[s]))]
    scales = {s: float(np.clip(m / ref, *SOURCE_SCALE_LIMITS)) for s, m in medians.items()}
    return {s: f for s, f in scales.items() if abs(f - 1.0) > 0.02}


def _size_factors(variants: dict[str, list[GlyphVariant]]) -> dict[str, float]:
    heights = _ink_heights(variants, lambda v: v.char)
    if len(heights) < 4:
        return {}
    per_char = {c: float(np.median(h)) for c, h in heights.items()}
    target = float(np.median(list(per_char.values())))
    factors = {c: float(np.clip((target / h) ** SIZE_PULL, *SIZE_LIMITS)) for c, h in per_char.items() if h > 0}
    return {c: f for c, f in factors.items() if abs(f - 1.0) > 0.01}


def _size_factor_for(char: str, factors: dict[str, float]) -> float:
    base = DIACRITIC_DECOMPOSITION[char][0] if char in DIACRITIC_DECOMPOSITION and char.islower() else char
    return factors.get(base, 1.0)


# ------------------------------------------------------------------ main


def harmonize(library: GlyphLibrary, stroke_strength: float = 0.8) -> tuple[GlyphLibrary, HarmonizeReport]:
    """Return a cleaned-up copy of ``library`` (see the module docstring) and a report."""
    report = HarmonizeReport()
    variants: dict[str, list[GlyphVariant]] = {}
    for char, vs in library.items():
        fixed = [_reanchor(v) for v in vs]
        report.reanchored += sum(a is not b for a, b in zip(vs, fixed))
        variants[char] = fixed

    report.source_scale = _source_scales(variants)
    if report.source_scale:
        variants = {c: [replace(v, x_height=v.x_height * report.source_scale.get(v.source, 1.0)) for v in vs]
                    for c, vs in variants.items()}

    letter_height = _letter_height(variants)
    for char, vs in variants.items():
        placed = [_place_mark(v, letter_height) for v in vs]
        report.marks_placed += sum(a is not b for a, b in zip(vs, placed))
        variants[char] = placed

    for char, vs in list(variants.items()):
        reasons = _outliers(vs)
        if reasons:
            report.rejected[char] = [(v.id, reasons[v.id]) for v in vs if v.id in reasons]
            variants[char] = [v for v in vs if v.id not in reasons]

    report.size_factors = _size_factors(variants)
    if report.size_factors:
        variants = {c: [replace(v, x_height=v.x_height / _size_factor_for(c, report.size_factors)) for v in vs]
                    for c, vs in variants.items()}

    if stroke_strength > 0:
        variants = _normalize_strokes(variants, stroke_strength, report)

    out = GlyphLibrary()
    for vs in variants.values():
        for v in vs:
            out.add(v)
    if report.rejected:
        log.info("Harmonizacja glifów: pominięto %d odstających wariantów (%s)", report.rejected_count,
                 ", ".join(f"{c}×{len(r)}" for c, r in report.rejected.items()))
    return out, report


def _normalize_strokes(variants: dict[str, list[GlyphVariant]], strength: float,
                       report: HarmonizeReport) -> dict[str, list[GlyphVariant]]:
    widths = {v.id: stroke_width(v.alpha) for vs in variants.values() for v in vs}
    relative = [widths[v.id] / v.x_height for vs in variants.values() for v in vs if widths[v.id] > 0 and v.x_height > 0]
    if len(relative) < 3:
        return variants
    report.stroke_width = target = float(np.median(relative))
    out: dict[str, list[GlyphVariant]] = {}
    for char, vs in variants.items():
        fixed = []
        for v in vs:
            width = widths[v.id]
            delta = float(np.clip((target * v.x_height - width) * strength, -0.3 * width, 0.4 * width)) if width else 0.0
            if abs(delta) >= MIN_STROKE_CHANGE:
                alpha, pad = adjust_stroke(v.alpha, delta)
                if pad:
                    v = replace(v, alpha=alpha, baseline=v.baseline + pad)
                    report.stroke_adjusted += 1
            fixed.append(v)
        out[char] = fixed
    return out
