"""Procedural pen strokes.

Used where a *drawn* element is needed rather than a scanned glyph: fraction
bars, radical signs, diacritic marks composed onto base letters, placeholder
boxes for missing characters and ruled paper lines. Strokes are rendered with
4× supersampling, a slightly varying width and small positional jitter so they
do not look like perfect vector graphics.
"""

from __future__ import annotations

from collections.abc import Sequence

import cv2
import numpy as np

Point = tuple[float, float]

_SS = 4  # supersampling factor


def bezier(p0: Point, p1: Point, p2: Point, p3: Point, n: int = 24) -> list[Point]:
    """Sample a cubic Bézier curve."""
    t = np.linspace(0.0, 1.0, n)[:, None]
    pts = ((1 - t) ** 3) * np.array(p0) + 3 * ((1 - t) ** 2) * t * np.array(p1) \
        + 3 * (1 - t) * t**2 * np.array(p2) + t**3 * np.array(p3)
    return [(float(x), float(y)) for x, y in pts]


def arc(cx: float, cy: float, rx: float, ry: float, start_deg: float, end_deg: float, n: int = 24) -> list[Point]:
    """Sample an elliptical arc (angles in degrees, y axis pointing down)."""
    angles = np.radians(np.linspace(start_deg, end_deg, n))
    return [(cx + rx * float(np.cos(a)), cy + ry * float(np.sin(a))) for a in angles]


def jitter_path(path: Sequence[Point], amount: float, rng: np.random.Generator) -> list[Point]:
    """Add smooth low-frequency jitter (hand tremor) to a path."""
    if amount <= 0 or len(path) < 2:
        return list(path)
    pts = np.asarray(path, dtype=np.float64)
    noise = rng.normal(0.0, amount, size=pts.shape)
    size = min(5, len(pts))
    if size >= 3:
        kernel = np.ones(size) / size
        for axis in range(2):
            noise[:, axis] = np.convolve(noise[:, axis], kernel, mode="same")
    noise[0] *= 0.5
    noise[-1] *= 0.5
    return [(float(x), float(y)) for x, y in pts + noise]


def draw_strokes(canvas: np.ndarray, paths: Sequence[Sequence[Point]], width: float,
                 rng: np.random.Generator | None = None, width_jitter: float = 0.15,
                 intensity: int = 235) -> np.ndarray:
    """Draw pen strokes onto an alpha canvas (in place, ``np.maximum``).

    Args:
        canvas: ``uint8`` alpha array (modified in place and returned).
        paths: polylines in canvas pixel coordinates.
        width: nominal stroke width in pixels (sub-pixel values allowed).
        rng: random generator for width variation (``None`` → constant width).
        width_jitter: relative width variation along the stroke.
        intensity: maximum alpha of the ink (slightly below 255 looks natural).
    """
    h, w = canvas.shape
    big = np.zeros((h * _SS, w * _SS), np.uint8)
    for path in paths:
        if len(path) == 0:
            continue
        pts = np.asarray(path, dtype=np.float64) * _SS
        if len(pts) == 1:
            radius = max(1, int(round(width * _SS / 2)))
            cv2.circle(big, (int(round(pts[0, 0])), int(round(pts[0, 1]))), radius, 255, -1, cv2.LINE_AA)
            continue
        n = len(pts) - 1
        for i in range(n):
            factor = 1.0
            if rng is not None and width_jitter > 0:
                factor = float(np.clip(1.0 + rng.normal(0.0, width_jitter), 0.6, 1.4))
            # taper at the ends of the stroke
            pos = (i + 0.5) / n
            taper = 0.75 + 0.25 * min(1.0, 4.0 * min(pos, 1.0 - pos) + 0.3)
            thickness = max(1, int(round(width * _SS * factor * taper)))
            a = (int(round(pts[i, 0])), int(round(pts[i, 1])))
            b = (int(round(pts[i + 1, 0])), int(round(pts[i + 1, 1])))
            cv2.line(big, a, b, 255, thickness, cv2.LINE_AA)
            cv2.circle(big, b, max(1, thickness // 2), 255, -1, cv2.LINE_AA)
    small = cv2.resize(big, (w, h), interpolation=cv2.INTER_AREA)
    small = (small.astype(np.float32) * (intensity / 255.0)).astype(np.uint8)
    np.maximum(canvas, small, out=canvas)
    return canvas


def estimate_stroke_width(alpha: np.ndarray, threshold: int = 100) -> float:
    """Estimate pen width of an ink image as ``2 * area / perimeter``."""
    mask = (alpha > threshold).astype(np.uint8)
    area = float(mask.sum())
    if area < 4:
        return 2.0
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    perimeter = sum(cv2.arcLength(c, True) for c in contours)
    if perimeter <= 0:
        return 2.0
    return float(np.clip(2.0 * area / perimeter, 1.0, 40.0))


def polyline_canvas(paths: Sequence[Sequence[Point]], width: float, rng: np.random.Generator | None = None,
                    margin: float | None = None) -> tuple[np.ndarray, float, float]:
    """Render paths on a tight canvas.

    Returns:
        ``(alpha, offset_x, offset_y)`` — offsets that were subtracted from the
        path coordinates (add them back to map canvas → original coordinates).
    """
    pts = np.concatenate([np.asarray(p, dtype=np.float64) for p in paths if len(p)], axis=0)
    margin = width * 1.5 + 2 if margin is None else margin
    x0, y0 = pts.min(axis=0) - margin
    x1, y1 = pts.max(axis=0) + margin
    canvas = np.zeros((int(np.ceil(y1 - y0)) + 1, int(np.ceil(x1 - x0)) + 1), np.uint8)
    shifted = [[(x - x0, y - y0) for x, y in path] for path in paths]
    draw_strokes(canvas, shifted, width, rng)
    return canvas, float(x0), float(y0)
