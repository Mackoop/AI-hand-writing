"""Rendering of characters with a regular font — *only* as a flagged fallback.

The glyph backend uses this when a character has no handwritten variant and
the ``missing_glyph_policy`` is ``font``. Every use produces a warning; a font
is never presented as handwriting.
"""

from __future__ import annotations

import functools
import logging
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from handwriting.core.ink import InkImage

log = logging.getLogger(__name__)

_CANDIDATES = [
    # Windows
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\calibri.ttf",
    # Linux
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    # macOS
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
]


@functools.lru_cache(maxsize=8)
def find_font(preferred: str | None = None) -> str | None:
    """Return a path to a TrueType font with Polish/Greek coverage, if any."""
    if preferred and Path(preferred).exists():
        return preferred
    env = os.environ.get("HANDWRITING_FALLBACK_FONT")
    if env and Path(env).exists():
        return env
    for candidate in _CANDIDATES:
        if Path(candidate).exists():
            return candidate
    try:  # matplotlib ships DejaVuSans
        import matplotlib

        dejavu = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
        if dejavu.exists():
            return str(dejavu)
    except ImportError:
        pass
    log.warning("Nie znaleziono czcionki TTF (platforma %s) — użyję wbudowanej czcionki Pillow", sys.platform)
    return None


@functools.lru_cache(maxsize=64)
def _font(path: str | None, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if path:
        return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def render_char(char: str, x_height_px: float, font_path: str | None = None) -> InkImage:
    """Render ``char`` with a font scaled so that its x-height matches."""
    path = find_font(font_path)
    probe = _font(path, 100)
    x_box = probe.getbbox("x", anchor="ls")
    font_x_height = max(1.0, float(-x_box[1]))  # top of 'x' above baseline
    size = max(6, int(round(100 * x_height_px / font_x_height)))
    font = _font(path, size)
    left, top, right, bottom = font.getbbox(char, anchor="ls")
    pad = max(2, size // 10)
    width = max(1, right - left) + 2 * pad
    height = max(1, bottom - top) + 2 * pad
    img = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(img)
    origin = (pad - left, pad - top)
    draw.text(origin, char, fill=255, font=font, anchor="ls")
    alpha = np.asarray(img, dtype=np.uint8)
    return InkImage(alpha, float(origin[1]), float(x_height_px), meta={"font_fallback": True, "char": char})
