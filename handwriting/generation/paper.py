"""Paper backgrounds (white, lined, grid) and ink compositing."""

from __future__ import annotations

import numpy as np

from handwriting.core.config import PageSettings
from handwriting.utils.images import hex_to_rgb


def render_paper(settings: PageSettings, geometry: "PageGeometry", seed: int = 0) -> np.ndarray:  # noqa: F821
    """Render the empty page as a float32 RGB array in ``[0, 255]``."""
    h, w = geometry.height_px, geometry.width_px
    page = np.empty((h, w, 3), np.float32)
    page[...] = np.array(hex_to_rgb(settings.paper_color), np.float32)
    rng = np.random.default_rng(seed)
    # very subtle paper grain so the page does not look like flat vector output
    grain = rng.normal(0.0, 1.2, size=(h // 4 + 1, w // 4 + 1)).astype(np.float32)
    grain = np.kron(grain, np.ones((4, 4), np.float32))[:h, :w]
    page += grain[..., None]
    line_rgb = np.array(hex_to_rgb(settings.line_color), np.float32)
    thickness = max(1, int(round(0.18 * geometry.px_per_mm)))
    if settings.paper == "lined":
        y = geometry.first_baseline
        while y < h - geometry.px_per_mm * 5:
            _hline(page, int(round(y)), thickness, line_rgb, 0.85)
            y += geometry.line_pitch
        if settings.margin_line:
            x = int(round(geometry.margin_left - 3 * geometry.px_per_mm))
            _vline(page, max(x, 0), thickness, np.array(hex_to_rgb(settings.margin_line_color), np.float32), 0.8)
    elif settings.paper == "grid":
        step = geometry.grid_px
        y = geometry.first_baseline % step
        while y < h:
            _hline(page, int(round(y)), max(1, thickness - 1), line_rgb, 0.7)
            y += step
        x = geometry.margin_left % step
        while x < w:
            _vline(page, int(round(x)), max(1, thickness - 1), line_rgb, 0.7)
            x += step
        if settings.margin_line:
            xm = int(round(geometry.margin_left - 3 * geometry.px_per_mm))
            _vline(page, max(xm, 0), thickness, np.array(hex_to_rgb(settings.margin_line_color), np.float32), 0.8)
    return np.clip(page, 0, 255)


def _hline(page: np.ndarray, y: int, thickness: int, rgb: np.ndarray, opacity: float) -> None:
    y0, y1 = max(0, y - thickness // 2), min(page.shape[0], y - thickness // 2 + thickness)
    if y0 < y1:
        page[y0:y1] = page[y0:y1] * (1 - opacity) + rgb * opacity


def _vline(page: np.ndarray, x: int, thickness: int, rgb: np.ndarray, opacity: float) -> None:
    x0, x1 = max(0, x - thickness // 2), min(page.shape[1], x - thickness // 2 + thickness)
    if x0 < x1:
        page[:, x0:x1] = page[:, x0:x1] * (1 - opacity) + rgb * opacity


def composite_ink(page: np.ndarray, alpha: np.ndarray, x: int, y: int, ink_rgb: tuple[int, int, int],
                  opacity: float = 1.0) -> None:
    """Blend an ink alpha mask onto an RGB float page at (x, y), clipped to the page."""
    h, w = alpha.shape
    ph, pw = page.shape[:2]
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + w, pw), min(y + h, ph)
    if x0 >= x1 or y0 >= y1:
        return
    a = alpha[y0 - y : y1 - y, x0 - x : x1 - x].astype(np.float32)[..., None] * (opacity / 255.0)
    region = page[y0:y1, x0:x1]
    region *= 1.0 - a
    region += a * np.array(ink_rgb, np.float32)


def to_uint8(page: np.ndarray) -> np.ndarray:
    return np.clip(page + 0.5, 0, 255).astype(np.uint8)
