"""The :class:`InkImage` type — a piece of handwriting with typographic metrics.

All generators (glyph composer, font fallback, math renderer) return ink as an
alpha mask plus the vertical position of the baseline and the x-height. The
page layout engine only needs these three values to place words on lines,
regardless of which backend produced them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from handwriting.utils.images import alpha_bbox

WARP_CELL = 0.5  # distance between the nodes of the elastic warp grid (× x-height)


@dataclass
class InkImage:
    """Alpha mask of ink with metrics.

    Attributes:
        alpha: ``uint8`` array ``H×W``; 255 = full ink, 0 = paper.
        baseline: y coordinate (pixels from the top) of the writing baseline.
        x_height: height of lowercase letters (pixels) used for scaling.
        warnings: human readable warnings produced while generating
            (e.g. missing glyph substituted).
        meta: free-form metadata (source, glyph ids, seeds...).
    """

    alpha: np.ndarray
    baseline: float
    x_height: float
    warnings: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    @property
    def height(self) -> int:
        return int(self.alpha.shape[0])

    @property
    def width(self) -> int:
        return int(self.alpha.shape[1])

    @property
    def ascent(self) -> float:
        """Distance from the top edge to the baseline."""
        return float(self.baseline)

    @property
    def descent(self) -> float:
        """Distance from the baseline to the bottom edge."""
        return float(self.height - self.baseline)

    def is_empty(self) -> bool:
        return self.alpha.size == 0 or int(self.alpha.max(initial=0)) < 24

    @staticmethod
    def blank(width: int, height: int, baseline: float, x_height: float) -> "InkImage":
        """Create an empty (transparent) ink image."""
        return InkImage(np.zeros((max(height, 1), max(width, 1)), np.uint8), baseline, x_height)

    def copy(self) -> "InkImage":
        return InkImage(self.alpha.copy(), self.baseline, self.x_height, list(self.warnings), dict(self.meta))

    def trimmed(self, pad: int = 1, horizontal_only: bool = False) -> "InkImage":
        """Crop to the ink bounding box (keeps baseline consistent)."""
        box = alpha_bbox(self.alpha)
        if box is None:
            return self.copy()
        x0, y0, x1, y1 = box
        x0, x1 = max(0, x0 - pad), min(self.width, x1 + pad)
        if horizontal_only:
            y0, y1 = 0, self.height
        else:
            y0, y1 = max(0, y0 - pad), min(self.height, y1 + pad)
        return InkImage(self.alpha[y0:y1, x0:x1].copy(), self.baseline - y0, self.x_height,
                        list(self.warnings), dict(self.meta))

    def scaled(self, factor: float) -> "InkImage":
        """Resize by ``factor`` (area interpolation when shrinking)."""
        if abs(factor - 1.0) < 1e-3:
            return self.copy()
        new_w = max(1, int(round(self.width * factor)))
        new_h = max(1, int(round(self.height * factor)))
        interp = cv2.INTER_AREA if factor < 1.0 else cv2.INTER_CUBIC
        alpha = cv2.resize(self.alpha, (new_w, new_h), interpolation=interp)
        return InkImage(alpha, self.baseline * factor, self.x_height * factor,
                        list(self.warnings), dict(self.meta))

    def scaled_to_x_height(self, target_x_height: float) -> "InkImage":
        """Resize so that the x-height matches ``target_x_height`` pixels."""
        if self.x_height <= 0:
            return self.copy()
        return self.scaled(target_x_height / self.x_height)

    def padded(self, left: int = 0, top: int = 0, right: int = 0, bottom: int = 0) -> "InkImage":
        alpha = np.pad(self.alpha, ((top, bottom), (left, right)))
        return InkImage(alpha, self.baseline + top, self.x_height, list(self.warnings), dict(self.meta))

    def sheared(self, shear: float) -> "InkImage":
        """Apply a horizontal shear (slant) around the baseline.

        ``shear`` is ``tan(angle)``; positive values slant to the right.
        """
        if abs(shear) < 1e-4:
            return self.copy()
        h, w = self.alpha.shape
        extra = int(np.ceil(abs(shear) * h)) + 2
        # x' = x + shear * (baseline - y) + offset, offset keeps x' >= 0
        offset = shear * (h - self.baseline) if shear > 0 else -shear * self.baseline
        matrix = np.float32([[1, -shear, shear * self.baseline + offset], [0, 1, 0]])
        out = cv2.warpAffine(self.alpha, matrix, (w + extra, h), flags=cv2.INTER_LINEAR, borderValue=0)
        return InkImage(out, self.baseline, self.x_height, list(self.warnings), dict(self.meta)).trimmed(
            pad=1, horizontal_only=True)

    def rotated(self, degrees: float) -> "InkImage":
        """Rotate by a small angle around the point on the baseline at the left edge."""
        if abs(degrees) < 1e-3:
            return self.copy()
        h, w = self.alpha.shape
        pad = int(np.ceil(max(h, w) * abs(np.sin(np.radians(degrees))))) + 2
        src = np.pad(self.alpha, pad)
        center = (float(pad), float(self.baseline + pad))
        matrix = cv2.getRotationMatrix2D(center, degrees, 1.0)
        out = cv2.warpAffine(src, matrix, (src.shape[1], src.shape[0]), flags=cv2.INTER_LINEAR, borderValue=0)
        rotated = InkImage(out, self.baseline + pad, self.x_height, list(self.warnings), dict(self.meta))
        return rotated.trimmed(pad=1)

    def transformed(self, scale: float, shear: float = 0.0, warp: float = 0.0,
                    rng: np.random.Generator | None = None, shift_y: float = 0.0) -> "InkImage":
        """Scale, slant, bend and shift the ink with a single resampling.

        The slant (``shear`` = tan(angle), around the baseline), a smooth
        elastic warp and a sub-pixel vertical shift are applied in one remap at
        the source resolution, and only then is the ink resized (area
        averaging when shrinking). Slanting after shrinking a letter to a few
        pixels would resample it twice and blur the strokes.

        ``warp`` is the σ of random displacements (× x-height) on a grid of
        nodes :data:`WARP_CELL` x-heights apart, so narrow and wide letters
        bend alike instead of thin letters being squeezed across the stroke.

        The returned baseline is a whole pixel row and the letter stands
        ``shift_y`` output pixels below it, so placing the result by its
        baseline puts the letter exactly (sub-pixel) where it belongs.
        """
        if self.alpha.size == 0 or scale <= 0:
            return self.copy()
        h, w = self.alpha.shape
        b = self.baseline
        amplitude = warp * self.x_height if rng is not None else 0.0
        bend = amplitude >= 0.05
        spread = 2.5 * amplitude if bend else 0.0
        pad_x = int(np.ceil(abs(shear) * max(b, h - b) + spread)) + 2
        pad_y = int(np.ceil(spread + 0.5 / scale)) + 2
        height, width = h + 2 * pad_y, w + 2 * pad_x
        # edge coordinates scale exactly by ``scale`` in cv2.resize (INTER_AREA and INTER_CUBIC)
        natural = (b + pad_y) * scale
        baseline = round(natural - shift_y)
        ty = (baseline + shift_y - natural) / scale
        if not bend and abs(shear) < 1e-4 and abs(ty) < 1e-3:
            out = np.pad(self.alpha, ((pad_y, pad_y), (pad_x, pad_x)))
        else:
            xs, ys = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
            src_y = ys - np.float32(pad_y + ty)
            src_x = xs - np.float32(pad_x) - np.float32(shear) * (np.float32(b - 0.5) - src_y)
            if bend:
                cell = max(2.0, WARP_CELL * self.x_height)
                shape = (2, int(np.ceil(height / cell)) + 1, int(np.ceil(width / cell)) + 1)
                grid = np.clip(rng.normal(0.0, amplitude, size=shape), -spread, spread).astype(np.float32)
                src_x += cv2.resize(grid[0], (width, height), interpolation=cv2.INTER_CUBIC)
                src_y += cv2.resize(grid[1], (width, height), interpolation=cv2.INTER_CUBIC)
            out = cv2.remap(self.alpha, src_x, src_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        if abs(scale - 1.0) >= 1e-3:
            interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
            out = cv2.resize(out, None, fx=scale, fy=scale, interpolation=interp)
        result = InkImage(out, float(baseline), self.x_height * scale, list(self.warnings), dict(self.meta))
        return result.trimmed(pad=1)


def hstack_on_baseline(parts: list[tuple[InkImage, int]], x_height: float | None = None) -> InkImage:
    """Concatenate ink images horizontally, aligning their baselines.

    Args:
        parts: list of ``(ink, x_offset)``; offsets are absolute x positions of
            each part's left edge in the output.
        x_height: x-height recorded on the result (defaults to the first part).
    """
    if not parts:
        return InkImage.blank(1, 1, 0, x_height or 1)
    ascent = max(p.ascent for p, _ in parts)
    descent = max(p.descent for p, _ in parts)
    width = max(x + p.width for p, x in parts) - min(0, min(x for _, x in parts))
    shift = -min(0, min(x for _, x in parts))
    height = int(np.ceil(ascent + descent))
    canvas = np.zeros((max(height, 1), max(width, 1)), np.uint8)
    warnings: list[str] = []
    for ink, x in parts:
        top = int(round(ascent - ink.baseline))
        paste_max(canvas, ink.alpha, x + shift, top)
        warnings.extend(ink.warnings)
    result = InkImage(canvas, float(ascent), x_height if x_height is not None else parts[0][0].x_height)
    result.warnings = list(dict.fromkeys(warnings))
    return result


def paste_max(canvas: np.ndarray, alpha: np.ndarray, x: int, y: int) -> None:
    """Paste ``alpha`` onto ``canvas`` at (x, y) using per-pixel maximum (clipped)."""
    h, w = alpha.shape
    ch, cw = canvas.shape
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + w, cw), min(y + h, ch)
    if x0 >= x1 or y0 >= y1:
        return
    region = canvas[y0:y1, x0:x1]
    np.maximum(region, alpha[y0 - y : y1 - y, x0 - x : x1 - x], out=region)


def estimate_metrics(alpha: np.ndarray, threshold: int = 60) -> tuple[float, float]:
    """Estimate baseline and x-height of a word image from its row ink profile.

    The "core" band of a word (the x-height zone) contains the most ink per row.
    Rows whose ink count exceeds 45 % of the profile's high percentile form the
    core; its lower edge is the baseline and its extent the x-height. Works for
    generated word images where no other metric information is available.

    Returns:
        ``(baseline_y, x_height)`` in pixels.
    """
    mask = alpha > threshold
    rows = mask.sum(axis=1).astype(np.float32)
    if rows.max(initial=0) <= 0:
        h = alpha.shape[0]
        return h * 0.75, h * 0.4
    kernel = np.array([1, 2, 3, 2, 1], np.float32)
    smooth = np.convolve(rows, kernel / kernel.sum(), mode="same")
    ref = np.percentile(smooth[smooth > 0], 90) if (smooth > 0).any() else smooth.max()
    core = np.flatnonzero(smooth >= 0.45 * ref)
    if core.size == 0:
        h = alpha.shape[0]
        return h * 0.75, h * 0.4
    # take the longest contiguous run of core rows
    runs = np.split(core, np.flatnonzero(np.diff(core) > 1) + 1)
    run = max(runs, key=len)
    top, bottom = int(run[0]), int(run[-1]) + 1
    ink_rows = np.flatnonzero(rows > 0)
    x_height = max(float(bottom - top), 0.25 * float(ink_rows[-1] - ink_rows[0] + 1))
    return float(bottom), x_height
