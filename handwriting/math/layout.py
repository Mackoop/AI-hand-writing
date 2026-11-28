"""Two-dimensional layout of formula trees and rendering with handwritten glyphs.

A simplified TeX box model: every node becomes a :class:`Box` (width,
ascent, descent) containing handwritten glyph images and pen strokes.
Fractions put the bar on the math axis, scripts are raised/lowered and
scaled, big operators get limits above/below in display style, radicals and
large delimiters are drawn as strokes that grow with their content.

Handwritten glyphs of a formula vary exactly like the letters of a word
(the same "Zmienność pisma i glify" effects and switches): the formula is one
hand movement with shared size/slant/spacing offsets, a smaller part is drawn
per glyph and the vertical position follows the same smooth random walk.
There is no formula-only randomness: drawn strokes (fraction bars, radicals,
tall delimiters, symbols without a glyph) are clean pen lines, and variant
choice and variation use separate random streams, so switching an effect
changes only that effect.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import numpy as np

from handwriting.core.ink import InkImage, paste_max
from handwriting.generation.glyph_composer import (
    LETTER_SHARE,
    VERTICAL_RHO,
    GlyphComposer,
    WordStyle,
    child_rng,
    clipped_normal,
)
from handwriting.generation.strokes import draw_strokes, estimate_stroke_width
from handwriting.math import parser as P
from handwriting.math.procedural import big_operator, delimiter, procedural_symbol

log = logging.getLogger(__name__)

Point = tuple[float, float]

SCRIPT_SCALE = 0.7
SCRIPTSCRIPT_SCALE = 0.55
AXIS = 0.5  # math axis height (× x-height)
EM = 1.9  # em size (× x-height)


@dataclass
class Style:
    xh: float  # current x-height in px
    display: bool = False
    level: int = 0  # 0 text/display, 1 script, 2 scriptscript

    def script(self) -> "Style":
        factor = SCRIPT_SCALE if self.level == 0 else SCRIPTSCRIPT_SCALE / SCRIPT_SCALE
        return Style(self.xh * factor if self.level < 2 else self.xh, False, min(self.level + 1, 2))

    def fraction_part(self, frac_style: str) -> "Style":
        if frac_style == "display" or (frac_style == "auto" and self.display):
            return Style(self.xh, False, self.level)
        if self.level == 0:
            return Style(self.xh * 0.78, False, 1)
        return self.script()


@dataclass
class Box:
    width: float
    ascent: float
    descent: float
    parts: list[tuple[InkImage, float, float]] = field(default_factory=list)  # ink, x, baseline y (down +)
    strokes: list[tuple[list[Point], float]] = field(default_factory=list)
    cls: str = "ord"

    def shifted(self, dx: float, dy: float) -> tuple[list, list]:
        parts = [(ink, x + dx, y + dy) for ink, x, y in self.parts]
        strokes = [([(px + dx, py + dy) for px, py in path], w) for path, w in self.strokes]
        return parts, strokes


def _empty(cls: str = "ord") -> Box:
    return Box(0.0, 0.0, 0.0, cls=cls)


class MathRenderer:
    """Renders LaTeX (supported subset) as handwriting from a profile's glyphs."""

    def __init__(self, glyphs: GlyphComposer) -> None:
        self.glyphs = glyphs
        self.warnings: list[str] = []
        self._stroke = 2.0
        self._start(0)

    def _start(self, seed: int) -> None:
        """Random state of one formula: variant choice apart from variation, as in a word."""
        rng = np.random.default_rng(seed)
        self.picks, self.jitter = child_rng(rng), child_rng(rng)
        self.style = WordStyle.sample(self.glyphs.options, self.jitter)
        self._walk = clipped_normal(self.jitter, 1.0)  # vertical position of the next glyph (× σ)
        self._last_ids: dict[str, str] = {}

    # ------------------------------------------------------------------ API
    def render(self, latex: str, x_height: float, seed: int = 0, display: bool = False) -> InkImage:
        """Parse and render a formula; baseline of the result = formula baseline."""
        tree = P.parse_latex(latex)
        self._start(seed)
        self.warnings = []
        self._stroke = self._estimate_stroke(x_height)
        box = self.layout(tree, Style(x_height, display, 0))
        ink = self.draw(box, x_height)
        ink.warnings = list(dict.fromkeys(self.warnings))
        ink.meta.update({"latex": latex, "display": display})
        return ink

    def _estimate_stroke(self, xh: float) -> float:
        for char in "anoxe1":
            variants = self.glyphs.library.variants(char)
            if variants:
                v = variants[0]
                return max(1.0, estimate_stroke_width(v.alpha) * xh / max(v.x_height, 1.0))
        return max(1.2, 0.1 * xh)

    # ------------------------------------------------------------- drawing
    def draw(self, box: Box, x_height: float) -> InkImage:
        pad = int(math.ceil(self._stroke * 2 + 2))
        width = int(math.ceil(box.width)) + 2 * pad
        height = int(math.ceil(box.ascent + box.descent)) + 2 * pad
        canvas = np.zeros((max(height, 1), max(width, 1)), np.uint8)
        base_y = pad + box.ascent
        for ink, x, y in box.parts:
            paste_max(canvas, ink.alpha, int(round(pad + x)), int(round(base_y + y - ink.baseline)))
        for path, w in box.strokes:
            draw_strokes(canvas, [[(pad + px, base_y + py) for px, py in path]], w)
        ink = InkImage(canvas, float(base_y), float(x_height))
        return ink.trimmed(pad=1, horizontal_only=True)

    # -------------------------------------------------------------- glyphs
    def _handwritten(self, char: str, xh: float) -> InkImage | None:
        """A glyph of the library varied like a letter of a word (``None`` when skipped)."""
        dy = self._walk * self.glyphs.options.vertical_jitter * xh
        self._walk = VERTICAL_RHO * self._walk + math.sqrt(1.0 - VERTICAL_RHO**2) * clipped_normal(self.jitter, 1.0)
        ink, warnings = self.glyphs.glyph(char, xh, self.picks, self._last_ids, self.style, dy, child_rng(self.jitter))
        self.warnings.extend(warnings)
        return ink

    def _spacing_jitter(self) -> float:
        """Relative change of the next gap between atoms (letter spacing of a word)."""
        sigma = self.glyphs.options.letter_spacing_jitter * LETTER_SHARE
        return self.style.spacing + clipped_normal(self.jitter, sigma)

    def glyph(self, char: str, xh: float) -> InkImage:
        if self.glyphs.library.has(char):
            ink = self._handwritten(char, xh)
            if ink is not None:
                return ink
        proc = procedural_symbol(char, xh, self._stroke)
        if proc is not None:
            self.warnings.append(f"Symbol „{char}” narysowano kreskami (brak odręcznego glifu w bibliotece).")
            return proc
        ink = self._handwritten(char, xh)
        return ink if ink is not None else InkImage.blank(int(0.5 * xh), int(xh), xh, xh)

    def glyph_box(self, char: str, style: Style, cls: str) -> Box:
        ink = self.glyph(char, style.xh)
        return Box(float(ink.width), float(ink.baseline), float(ink.height - ink.baseline), [(ink, 0.0, 0.0)], cls=cls)

    def word_box(self, text: str, style: Style, cls: str = "ord") -> Box:
        parts: list[tuple[InkImage, float, float]] = []
        x = 0.0
        ascent = descent = 0.0
        for i, word in enumerate(text.split(" ")):
            if not word:
                x += 0.33 * EM * style.xh
                continue
            ink = self.glyphs.compose_word(word, style.xh, child_rng(self.picks))
            self.warnings.extend(ink.warnings)
            parts.append((ink, x, 0.0))
            ascent, descent = max(ascent, ink.baseline), max(descent, ink.height - ink.baseline)
            x += ink.width + 0.33 * EM * style.xh
        width = max(0.0, x - 0.33 * EM * style.xh)
        return Box(width, ascent or style.xh, descent, parts, cls=cls)

    # -------------------------------------------------------------- layout
    def layout(self, node: P.Node, style: Style) -> Box:
        method = getattr(self, f"_layout_{type(node).__name__.lower()}")
        return method(node, style)

    def _layout_sym(self, node: P.Sym, style: Style) -> Box:
        return self.glyph_box(node.char, style, node.cls)

    def _layout_text(self, node: P.Text, style: Style) -> Box:
        return self.word_box(node.text, style, "op" if node.function else "ord")

    def _layout_space(self, node: P.Space, style: Style) -> Box:
        return Box(node.em * EM * style.xh, 0.0, 0.0, cls="space")

    def _layout_group(self, node: P.Group, style: Style) -> Box:
        boxes = []
        prev_cls: str | None = None
        for item in node.items:
            box = self.layout(item, style)
            if box.cls == "bin" and prev_cls in (None, "bin", "rel", "open", "punct", "op"):
                box.cls = "ord"  # unary minus/plus
            boxes.append(box)
            if box.cls != "space":
                prev_cls = box.cls
        if boxes and boxes[-1].cls == "bin":
            boxes[-1].cls = "ord"
        return self._hlist(boxes, style)

    def _spacing(self, left: str, right: str, style: Style) -> float:
        em = EM * style.xh
        if "space" in (left, right):
            return 0.0
        base = 0.1 * style.xh
        if style.level > 0:
            return base + (0.1 * em if "rel" in (left, right) else 0.0)
        if left == "rel" or right == "rel":
            return base + 0.28 * em
        if left == "bin" or right == "bin":
            return base + 0.22 * em
        if left == "punct":
            return base + 0.17 * em
        if (left == "op" and right in ("ord", "inner", "open")) or (right == "op" and left in ("ord", "close", "inner")):
            return base + 0.17 * em
        return base

    def _hlist(self, boxes: list[Box], style: Style) -> Box:
        if not boxes:
            return _empty()
        out = Box(0.0, 0.0, 0.0, cls=boxes[0].cls if len(boxes) == 1 else "ord")
        x = 0.0
        prev: Box | None = None
        for box in boxes:
            if prev is not None:
                x += self._spacing(prev.cls, box.cls, style) * max(0.0, 1.0 + self._spacing_jitter())
            parts, strokes = box.shifted(x, 0.0)
            out.parts.extend(parts)
            out.strokes.extend(strokes)
            out.ascent = max(out.ascent, box.ascent)
            out.descent = max(out.descent, box.descent)
            x += box.width
            prev = box
        out.width = x
        return out

    def _place(self, target: Box, box: Box, dx: float, dy: float) -> None:
        parts, strokes = box.shifted(dx, dy)
        target.parts.extend(parts)
        target.strokes.extend(strokes)
        target.width = max(target.width, dx + box.width)
        target.ascent = max(target.ascent, box.ascent - dy)
        target.descent = max(target.descent, box.descent + dy)

    # --------------------------------------------------------------- scripts
    def _layout_scripts(self, node: P.Scripts, style: Style) -> Box:
        xh = style.xh
        sub_style = style.script()
        base_node = node.base
        limits = (isinstance(base_node, P.BigOp) and base_node.limits and style.display) or \
                 (isinstance(base_node, P.Text) and base_node.function and base_node.limits and style.display)
        base = self.layout(base_node, style)
        sup = self.layout(node.sup, sub_style) if node.sup is not None else None
        sub = self.layout(node.sub, sub_style) if node.sub is not None else None
        if limits:
            return self._limits(base, sup, sub, xh)
        out = Box(0.0, 0.0, 0.0, cls=base.cls)
        self._place(out, base, 0.0, 0.0)
        gap = 0.08 * xh
        is_integral = isinstance(base_node, P.BigOp) and not base_node.limits
        u = d = 0.0
        if sup is not None:
            u = max(0.75 * xh, base.ascent - 0.45 * sup.ascent - 0.5 * sup.descent)
        if sub is not None:
            d = max(0.32 * xh, sub.ascent - 0.9 * xh, base.descent * 0.6 if is_integral else 0.0)
        if sup is not None and sub is not None:
            clearance = (u - sup.descent) - (sub.ascent - d)
            if clearance < 0.3 * xh:
                u += 0.3 * xh - clearance
        if sup is not None:
            self._place(out, sup, base.width + gap, -u)
        if sub is not None:
            kern = -0.25 * xh if is_integral else 0.0
            self._place(out, sub, base.width + gap + kern, d)
        return out

    def _limits(self, base: Box, sup: Box | None, sub: Box | None, xh: float) -> Box:
        width = max(base.width, sup.width if sup else 0.0, sub.width if sub else 0.0)
        out = Box(0.0, 0.0, 0.0, cls="op")
        self._place(out, base, (width - base.width) / 2, 0.0)
        gap = 0.18 * xh
        if sup is not None:
            self._place(out, sup, (width - sup.width) / 2, -(base.ascent + gap + sup.descent))
        if sub is not None:
            self._place(out, sub, (width - sub.width) / 2, base.descent + gap + sub.ascent)
        out.width = width
        return out

    # -------------------------------------------------------------- big ops
    def _layout_bigop(self, node: P.BigOp, style: Style) -> Box:
        xh = style.xh
        size = xh * ((1.75 if node.char in "∫∬∭∮" else 1.6) if style.display else 1.1)
        ink = self._handwritten(node.char, size) if self.glyphs.library.has(node.char) else None
        if ink is None:
            ink = big_operator(node.char, size, self._stroke)
            self.warnings.append(f"Symbol „{node.char}” narysowano kreskami (brak odręcznego glifu w bibliotece).")
        # centre vertically on the math axis
        height = float(ink.height)
        ascent = AXIS * xh + height / 2
        return Box(float(ink.width), ascent, height - ascent, [(ink, 0.0, ink.baseline - ascent)], cls="op")

    # ------------------------------------------------------------- fractions
    def _layout_frac(self, node: P.Frac, style: Style) -> Box:
        xh = style.xh
        part = style.fraction_part(node.style)
        num = self.layout(node.num, part)
        den = self.layout(node.den, part)
        gap = (0.3 if style.display else 0.22) * xh
        width = max(num.width, den.width) + 0.4 * xh
        axis = AXIS * xh
        out = Box(0.0, 0.0, 0.0, cls="inner")
        self._place(out, num, (width - num.width) / 2, -(axis + gap + num.descent))
        self._place(out, den, (width - den.width) / 2, -axis + gap + den.ascent)
        out.strokes.append(([(0.1 * xh, -axis), (width - 0.1 * xh, -axis)], self._stroke))
        out.width = width
        return out

    def _layout_binom(self, node: P.Binom, style: Style) -> Box:
        part = style.fraction_part("auto")
        top = self.layout(node.top, part)
        bottom = self.layout(node.bottom, part)
        xh = style.xh
        width = max(top.width, bottom.width) + 0.2 * xh
        inner = Box(0.0, 0.0, 0.0, cls="inner")
        self._place(inner, top, (width - top.width) / 2, -(AXIS * xh + 0.25 * xh + top.descent))
        self._place(inner, bottom, (width - bottom.width) / 2, -AXIS * xh + 0.25 * xh + bottom.ascent)
        inner.width = width
        return self._delimit("(", inner, ")", style)

    # --------------------------------------------------------------- radicals
    def _layout_sqrt(self, node: P.Sqrt, style: Style) -> Box:
        xh = style.xh
        body = self.layout(node.body, style)
        body_asc = max(body.ascent, xh)
        body_desc = max(body.descent, 0.1 * xh)
        top = -(body_asc + 0.25 * xh)
        bottom = body_desc + 0.1 * xh
        h = bottom - top
        ws = 0.55 * xh + 0.08 * h
        tick_y = bottom - 0.42 * h
        index_box = self.layout(node.index, style.script().script()) if node.index is not None else None
        shift = max(0.0, index_box.width - 0.35 * ws) if index_box else 0.0
        out = Box(0.0, 0.0, 0.0, cls="ord")
        path = [(shift, tick_y + 0.08 * xh), (shift + 0.18 * ws, tick_y - 0.05 * xh), (shift + 0.45 * ws, bottom),
                (shift + ws, top), (shift + ws + body.width + 0.25 * xh, top)]
        out.strokes.append((path, self._stroke))
        self._place(out, body, shift + ws + 0.12 * xh, 0.0)
        if index_box is not None:
            self._place(out, index_box, shift + 0.25 * ws - index_box.width, tick_y - 0.2 * xh - index_box.descent)
        out.width = shift + ws + body.width + 0.3 * xh
        out.ascent = max(out.ascent, -top + self._stroke)
        out.descent = max(out.descent, bottom)
        return out

    # ------------------------------------------------------------ delimiters
    def _layout_delimited(self, node: P.Delimited, style: Style) -> Box:
        return self._delimit(node.left, self.layout(node.body, style), node.right, style)

    def _delimit(self, left: str, body: Box, right: str, style: Style) -> Box:
        xh = style.xh
        axis = AXIS * xh
        extent = max(body.ascent - axis, body.descent + axis, 0.9 * xh) + 0.15 * xh
        boxes = []
        for char, cls in ((left, "open"), (None, "inner"), (right, "close")):
            if char is None:
                body.cls = "inner"
                boxes.append(body)
                continue
            if not char:
                continue
            boxes.append(self._delimiter_box(char, axis + extent, axis - extent, style, cls))
        return self._hlist(boxes, style)

    def _delimiter_box(self, char: str, top: float, bottom: float, style: Style, cls: str) -> Box:
        xh = style.xh
        has_glyph = self.glyphs.library.has(char)
        if top - bottom <= 2.3 * xh and has_glyph:
            return self.glyph_box(char, style, cls)
        ink = delimiter(char, top, bottom, xh, self._stroke)
        if ink is None:
            return self.glyph_box(char, style, cls)
        reason = "wysoki nawias" if has_glyph else "brak odręcznego glifu w bibliotece"
        self.warnings.append(f"Nawias „{char}” narysowano kreskami ({reason}).")
        return Box(float(ink.width), float(ink.baseline), float(ink.height - ink.baseline), [(ink, 0.0, 0.0)], cls=cls)

    # ---------------------------------------------------------------- accents
    def _layout_accent(self, node: P.Accent, style: Style) -> Box:
        xh = style.xh
        body = self.layout(node.body, style)
        out = Box(0.0, 0.0, 0.0, cls=body.cls)
        self._place(out, body, 0.0, 0.0)
        top = -(max(body.ascent, xh) + 0.2 * xh)
        x0, x1 = 0.05 * xh, max(body.width - 0.05 * xh, 0.3 * xh)
        kind = node.kind
        if kind in ("overline", "bar"):
            out.strokes.append(([(x0, top), (x1, top)], self._stroke))
        elif kind == "underline":
            y = max(body.descent, 0.1 * xh) + 0.2 * xh
            out.strokes.append(([(x0, y), (x1, y)], self._stroke))
        elif kind == "vec":
            out.strokes.append(([(x0, top), (x1, top)], self._stroke))
            out.strokes.append(([(x1 - 0.22 * xh, top - 0.15 * xh), (x1, top), (x1 - 0.22 * xh, top + 0.15 * xh)], self._stroke))
        elif kind in ("hat", "widehat"):
            mid = (x0 + x1) / 2
            out.strokes.append(([(mid - 0.25 * xh, top + 0.05 * xh), (mid, top - 0.2 * xh), (mid + 0.25 * xh, top + 0.05 * xh)], self._stroke))
        elif kind == "tilde":
            mid = (x0 + x1) / 2
            out.strokes.append(([(mid - 0.3 * xh, top), (mid - 0.1 * xh, top - 0.12 * xh), (mid + 0.1 * xh, top),
                                 (mid + 0.3 * xh, top - 0.12 * xh)], self._stroke))
        elif kind == "dot":
            out.strokes.append(([((x0 + x1) / 2, top)], self._stroke * 1.6))
        out.ascent = max(out.ascent, -top + 0.25 * xh)
        return out
