"""Image I/O and conversion helpers (PIL <-> NumPy, thumbnails, ink masks)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 400_000_000  # large 600-dpi scans are legitimate input


def load_image(path: str | Path, mode: str | None = None) -> Image.Image:
    """Load an image, applying EXIF orientation (phone photos) and optional mode."""
    with Image.open(path) as img:
        img.load()
        img = ImageOps.exif_transpose(img)
        if mode is not None and img.mode != mode:
            img = img.convert(mode)
        return img.copy()


def load_gray(path: str | Path) -> np.ndarray:
    """Load an image as a 2-D ``uint8`` grayscale array."""
    return np.asarray(load_image(path, "L"), dtype=np.uint8)


def to_gray(image: Image.Image | np.ndarray) -> np.ndarray:
    """Convert a PIL image or array (gray/RGB/RGBA) to ``uint8`` grayscale."""
    if isinstance(image, Image.Image):
        return np.asarray(image.convert("L"), dtype=np.uint8)
    arr = np.asarray(image)
    if arr.ndim == 2:
        return arr.astype(np.uint8, copy=False)
    if arr.shape[2] == 4:
        rgb = arr[..., :3].astype(np.float32)
        alpha = arr[..., 3:4].astype(np.float32) / 255.0
        arr = rgb * alpha + 255.0 * (1.0 - alpha)
    gray = arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114
    return np.clip(gray, 0, 255).astype(np.uint8)


def save_png(image: Image.Image | np.ndarray, path: str | Path) -> Path:
    """Save an image (PIL or array) as PNG, creating parent directories."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(image, np.ndarray):
        image = Image.fromarray(image)
    image.save(path, format="PNG", optimize=False)
    return path


def make_thumbnail(image: Image.Image | np.ndarray, max_size: int = 320) -> Image.Image:
    """Return a downscaled copy that fits in ``max_size`` × ``max_size``."""
    if isinstance(image, np.ndarray):
        image = Image.fromarray(image)
    thumb = image.copy()
    thumb.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
    return thumb


def save_thumbnail(image: Image.Image | np.ndarray, path: str | Path, max_size: int = 320) -> Path:
    """Save a JPEG thumbnail."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    thumb = make_thumbnail(image, max_size)
    if thumb.mode not in ("RGB", "L"):
        thumb = thumb.convert("RGB")
    thumb.save(path, format="JPEG", quality=85)
    return path


def gray_to_alpha(gray: np.ndarray, paper_level: int | None = None, ink_level: int | None = None,
                  gamma: float = 1.0) -> np.ndarray:
    """Turn a grayscale scan crop (dark ink on light paper) into an ink alpha mask.

    The mapping is linear between ``ink_level`` (alpha 255) and ``paper_level``
    (alpha 0). When levels are not given they are estimated from percentiles,
    which keeps natural stroke texture (pressure, antialiasing) instead of a
    hard binary threshold.
    """
    g = gray.astype(np.float32)
    if paper_level is None:
        paper_level = int(np.percentile(g, 90))
    if ink_level is None:
        ink_level = int(min(np.percentile(g, 1), paper_level - 40))
    span = max(float(paper_level - ink_level), 1.0)
    alpha = np.clip((paper_level - g) / span, 0.0, 1.0)
    if gamma != 1.0:
        alpha = alpha ** gamma
    return (alpha * 255.0).astype(np.uint8)


def alpha_bbox(alpha: np.ndarray, threshold: int = 24) -> tuple[int, int, int, int] | None:
    """Bounding box ``(x0, y0, x1, y1)`` (exclusive) of pixels above threshold."""
    mask = alpha > threshold
    if not mask.any():
        return None
    ys = np.flatnonzero(mask.any(axis=1))
    xs = np.flatnonzero(mask.any(axis=0))
    return int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1


def binarize(gray: np.ndarray, method: str = "otsu", block_size: int = 35, offset: int = 12) -> np.ndarray:
    """Binarize a grayscale image; returns ``bool`` mask where ``True`` = ink."""
    import cv2

    if method == "adaptive":
        block = block_size if block_size % 2 == 1 else block_size + 1
        out = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, offset)
        return out > 0
    _, out = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return out > 0


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    """Parse ``#RRGGBB`` (or ``RRGGBB``) into an RGB tuple."""
    value = color.strip().lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    if len(value) != 6:
        raise ValueError(f"Niepoprawny kolor: {color!r} (oczekiwano #RRGGBB)")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def alpha_to_rgba(alpha: np.ndarray, color: tuple[int, int, int] = (20, 30, 90)) -> Image.Image:
    """Colorize an alpha mask into an RGBA image (for previews)."""
    h, w = alpha.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = color
    rgba[..., 3] = alpha
    return Image.fromarray(rgba, "RGBA")


def alpha_preview(alpha: np.ndarray, color: tuple[int, int, int] = (20, 30, 90),
                  background: tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    """Render an alpha mask onto a solid background (RGB)."""
    a = alpha.astype(np.float32)[..., None] / 255.0
    bg = np.array(background, dtype=np.float32)[None, None, :]
    fg = np.array(color, dtype=np.float32)[None, None, :]
    rgb = bg * (1.0 - a) + fg * a
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
