"""Hand-drawn (procedural) math symbols and stretchable delimiters.

Used when the profile's glyph library has no handwritten variant of a
structural math symbol. Strokes are clean and tapered (see
:mod:`handwriting.generation.strokes`), without random tremor — they imitate a
pen, but they are not the user's handwriting, so callers report their use as
a warning.

Coordinates below are in x-height units with y pointing *up* from the
baseline; they are converted to pixel paths with y pointing down.
"""

from __future__ import annotations

import math

import numpy as np

from handwriting.core.ink import InkImage
from handwriting.generation.strokes import arc, bezier, draw_strokes

Path = list[tuple[float, float]]

_SHAPES: dict[str, tuple[float, list[Path]]] = {
    # char: (advance width, paths) in x-height units, y up
    "+": (0.8, [[(0.05, 0.45), (0.75, 0.45)], [(0.4, 0.1), (0.4, 0.8)]]),
    "−": (0.8, [[(0.05, 0.45), (0.75, 0.45)]]),
    "-": (0.6, [[(0.05, 0.45), (0.55, 0.45)]]),
    "=": (0.8, [[(0.05, 0.62), (0.75, 0.62)], [(0.05, 0.28), (0.75, 0.28)]]),
    "×": (0.7, [[(0.08, 0.12), (0.62, 0.72)], [(0.08, 0.72), (0.62, 0.12)]]),
    "·": (0.3, [[(0.15, 0.45)]]),
    "÷": (0.8, [[(0.05, 0.45), (0.75, 0.45)], [(0.4, 0.78)], [(0.4, 0.12)]]),
    "±": (0.8, [[(0.05, 0.55), (0.75, 0.55)], [(0.4, 0.2), (0.4, 0.9)], [(0.05, 0.0), (0.75, 0.0)]]),
    "<": (0.7, [[(0.62, 0.82), (0.08, 0.45), (0.62, 0.08)]]),
    ">": (0.7, [[(0.08, 0.82), (0.62, 0.45), (0.08, 0.08)]]),
    "≤": (0.7, [[(0.62, 0.95), (0.08, 0.6), (0.62, 0.25)], [(0.08, 0.0), (0.62, 0.0)]]),
    "≥": (0.7, [[(0.08, 0.95), (0.62, 0.6), (0.08, 0.25)], [(0.08, 0.0), (0.62, 0.0)]]),
    "≠": (0.8, [[(0.05, 0.62), (0.75, 0.62)], [(0.05, 0.28), (0.75, 0.28)], [(0.25, -0.05), (0.55, 0.95)]]),
    "→": (1.1, [[(0.05, 0.45), (1.0, 0.45)], [(0.75, 0.68), (1.02, 0.45), (0.75, 0.22)]]),
    "←": (1.1, [[(1.05, 0.45), (0.1, 0.45)], [(0.35, 0.68), (0.08, 0.45), (0.35, 0.22)]]),
    "⇒": (1.1, [[(0.05, 0.62), (0.9, 0.62)], [(0.05, 0.28), (0.9, 0.28)], [(0.72, 0.85), (1.02, 0.45), (0.72, 0.05)]]),
    "/": (0.6, [[(0.05, -0.3), (0.55, 1.5)]]),
    "|": (0.3, [[(0.15, -0.35), (0.15, 1.6)]]),
    "′": (0.3, [[(0.2, 1.55), (0.08, 1.05)]]),
    "°": (0.45, [arc(0.22, 1.35, 0.17, 0.17, 0, 360)]),
}


def _infinity() -> list[Path]:
    t = np.linspace(0, 2 * math.pi, 48)
    xs = 0.55 + 0.5 * np.cos(t) / (1 + np.sin(t) ** 2)
    ys = 0.45 + 0.95 * np.sin(t) * np.cos(t) / (1 + np.sin(t) ** 2)
    return [list(zip(xs.tolist(), ys.tolist()))]


def _approx() -> list[Path]:
    def wave(y: float) -> Path:
        return bezier((0.05, y), (0.3, y + 0.18), (0.5, y - 0.18), (0.75, y))
    return [wave(0.6), wave(0.28)]


_SHAPES["∞"] = (1.15, _infinity())
_SHAPES["≈"] = (0.8, _approx())


def _to_pixels(paths: list[Path], xh: float, pad: float, top: float) -> list[Path]:
    """Unit coords (y up, baseline 0) → pixel coords (y down) with ``top`` the highest unit y."""
    return [[(pad + x * xh, pad + (top - y) * xh) for x, y in path] for path in paths]


def _render(paths_units: list[Path], advance: float, xh: float, width: float) -> InkImage:
    ys = [y for p in paths_units for _, y in p]
    top, bottom = max(ys) + 0.1, min(ys) - 0.1
    pad = max(2.0, width * 1.5)
    h = int(math.ceil((top - bottom) * xh + 2 * pad)) + 1
    w = int(math.ceil(advance * xh + 2 * pad)) + 1
    canvas = np.zeros((h, w), np.uint8)
    draw_strokes(canvas, _to_pixels(paths_units, xh, pad, top), width)
    return InkImage(canvas, pad + top * xh, xh, meta={"procedural": True}).trimmed(pad=1, horizontal_only=True)


def procedural_symbol(char: str, xh: float, width: float | None = None) -> InkImage | None:
    """Draw a symbol; ``None`` if the symbol has no procedural shape."""
    width = width or max(1.2, 0.11 * xh)
    if char in _SHAPES:
        advance, paths = _SHAPES[char]
        return _render(paths, advance, xh, width)
    if char in ("∑", "∏", "∫", "∮"):
        return big_operator(char, xh, width)
    return None


def big_operator(char: str, size: float, width: float) -> InkImage:
    """∑, ∏, ∫ drawn with total height ≈ 1.6 × ``size`` (centred on the math axis later)."""
    if char == "∑":
        paths = [[(0.95, 1.25), (0.9, 1.45), (0.05, 1.45), (0.62, 0.72), (0.05, 0.0), (0.92, 0.0), (0.98, 0.22)]]
        adv = 1.05
    elif char == "∏":
        paths = [[(0.0, 1.45), (1.05, 1.45)], [(0.22, 1.45), (0.22, 0.0)], [(0.85, 1.45), (0.85, 0.0)]]
        adv = 1.1
    else:  # ∫ ∮
        paths = [bezier((0.72, 1.55), (0.5, 1.75), (0.38, 1.35), (0.36, 0.75))
                 + bezier((0.36, 0.75), (0.34, 0.1), (0.2, -0.3), (0.0, -0.1))[1:]]
        adv = 0.75
        if char == "∮":
            paths.append(arc(0.36, 0.72, 0.2, 0.22, 0, 360))
    return _render(paths, adv, size, width)


def delimiter(char: str, top: float, bottom: float, xh: float, width: float) -> InkImage | None:
    """Stretchable delimiter spanning from ``top`` (y up, units of px) to ``bottom``.

    ``top``/``bottom`` are pixel distances above/below the baseline
    (``bottom`` negative = below baseline).
    """
    h = (top - bottom) / xh  # height in x-height units
    lo = bottom / xh
    wd = min(0.55, 0.18 + 0.05 * h)
    if char in "(":
        paths = [bezier((wd, lo + h), (0.0, lo + h * 0.7), (0.0, lo + h * 0.3), (wd, lo))]
    elif char in ")":
        paths = [bezier((0.05, lo + h), (wd + 0.05, lo + h * 0.7), (wd + 0.05, lo + h * 0.3), (0.05, lo))]
    elif char == "[":
        paths = [[(wd, lo + h), (0.05, lo + h), (0.05, lo), (wd, lo)]]
    elif char == "]":
        paths = [[(0.05, lo + h), (wd, lo + h), (wd, lo), (0.05, lo)]]
    elif char == "{":
        mid = lo + h / 2
        paths = [bezier((wd, lo + h), (0.1, lo + h), (0.35, mid), (0.02, mid)),
                 bezier((0.02, mid), (0.35, mid), (0.1, lo), (wd, lo))]
    elif char == "}":
        mid = lo + h / 2
        paths = [bezier((0.02, lo + h), (wd - 0.08, lo + h), (wd - 0.33, mid), (wd, mid)),
                 bezier((wd, mid), (wd - 0.33, mid), (wd - 0.08, lo), (0.02, lo))]
    elif char in ("|", "‖"):
        paths = [[(0.1, lo + h), (0.1, lo)]]
        if char == "‖":
            paths.append([(0.3, lo + h), (0.3, lo)])
    else:
        return None
    return _render(paths, wd + 0.15, xh, width)
