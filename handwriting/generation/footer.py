"""Small footer on generated pages: where the note comes from + a request for a GitHub star.

Drawn in a regular font (it is not part of the handwriting) in the bottom
margin. Switched by ``page.star_footer`` (default on).
"""

from __future__ import annotations

import functools
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from handwriting.project import FOOTER_TEXT

FOOTER_GRAY = (150, 150, 150)
FOOTER_POINTS = 6.5  # font size in typographic points


@functools.lru_cache(maxsize=1)
def footer_font_path() -> str | None:
    """DejaVu Sans shipped with Matplotlib (always installed; has Polish letters)."""
    try:
        import matplotlib

        path = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
        return str(path) if path.exists() else None
    except ImportError:  # pragma: no cover - matplotlib is a dependency
        return None


@functools.lru_cache(maxsize=16)
def footer_font(size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = footer_font_path()
    return ImageFont.truetype(path, size_px) if path else ImageFont.load_default(size=size_px)


def draw_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, radius: float, fill) -> None:
    """Five-pointed star (font independent)."""
    points = []
    for i in range(10):
        r = radius if i % 2 == 0 else radius * 0.42
        angle = -math.pi / 2 + i * math.pi / 5
        points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    draw.polygon(points, fill=fill)


def draw_footer(image: Image.Image, dpi: int, center_y_px: float, text: str = FOOTER_TEXT,
                color: tuple[int, int, int] | int = FOOTER_GRAY) -> None:
    """Draw ``★ text`` centred horizontally at ``center_y_px`` (in place)."""
    size = max(8, round(FOOTER_POINTS / 72.0 * dpi))
    font = footer_font(size)
    draw = ImageDraw.Draw(image)
    if image.mode == "L" and isinstance(color, tuple):
        color = round(sum(color) / 3)
    text_w = draw.textlength(text, font=font)
    star_r = size * 0.45
    gap = size * 0.5
    total = 2 * star_r + gap + text_w
    x0 = (image.width - total) / 2
    draw_star(draw, x0 + star_r, center_y_px, star_r, color)
    draw.text((x0 + 2 * star_r + gap, center_y_px), text, font=font, fill=color, anchor="lm")


def add_page_footer(image: Image.Image, dpi: int, margin_bottom_mm: float) -> Image.Image:
    """Footer in the middle of the bottom margin (at most 8 mm above the edge)."""
    margin_px = margin_bottom_mm / 25.4 * dpi
    center = image.height - min(margin_px / 2, 8.0 / 25.4 * dpi)
    draw_footer(image, dpi, center)
    return image
