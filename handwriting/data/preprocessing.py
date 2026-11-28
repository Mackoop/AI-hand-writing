"""Page preprocessing: orientation, perspective, deskew, contrast, noise,
ruled-line removal and text-area detection.

Input is a scan/photo; output is a grayscale page with dark ink on white
paper. Every step is recorded in :attr:`PreprocessResult.steps` so the UI can
show what happened. Ruled-line removal is conservative: a line is removed only
if it spans most of the page width (height for grid lines) and pixels where
handwriting crosses it are kept — fraction bars, minus signs, underlines and
parts of letters are short and therefore never treated as paper lines.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from handwriting.core.config import PreprocessSettings
from handwriting.core.errors import PreprocessingError
from handwriting.utils.arrays import gaussian_smooth, runs

log = logging.getLogger(__name__)

WORK_MAX_DIM = 1600  # analysis resolution (full resolution is used for the output)


@dataclass
class PreprocessResult:
    image: np.ndarray  # uint8 grayscale, white paper
    text_bbox: tuple[int, int, int, int] | None
    steps: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------- utilities


def _downscale(gray: np.ndarray, max_dim: int = WORK_MAX_DIM) -> tuple[np.ndarray, float]:
    h, w = gray.shape
    scale = min(1.0, max_dim / max(h, w))
    if scale < 1.0:
        gray = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return gray, scale


def ink_mask(gray: np.ndarray) -> np.ndarray:
    """Binary ink mask (uint8 0/255) robust to uneven illumination."""
    h, w = gray.shape
    block = max(15, (min(h, w) // 40) | 1)
    adaptive = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, block, 15)
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return cv2.bitwise_and(adaptive, otsu)


def _rotate(gray: np.ndarray, angle_deg: float, border: int = 255) -> np.ndarray:
    """Rotate counter-clockwise by ``angle_deg`` around the centre, same size."""
    h, w = gray.shape
    matrix = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle_deg, 1.0)
    return cv2.warpAffine(gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT,
                          borderValue=border)


def rotate_quadrant(gray: np.ndarray, degrees: int) -> np.ndarray:
    """Rotate clockwise by 0/90/180/270 degrees without loss."""
    degrees %= 360
    if degrees == 90:
        return cv2.rotate(gray, cv2.ROTATE_90_CLOCKWISE)
    if degrees == 180:
        return cv2.rotate(gray, cv2.ROTATE_180)
    if degrees == 270:
        return cv2.rotate(gray, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return gray


# -------------------------------------------------------------- orientation


def _projection_score(mask: np.ndarray) -> float:
    profile = mask.sum(axis=1).astype(np.float64)
    if profile.sum() == 0:
        return 0.0
    profile /= profile.sum()
    return float(np.sum(profile**2) * len(profile))


def detect_quarter_turn(gray: np.ndarray) -> bool:
    """True when text lines run vertically (page scanned sideways)."""
    small, _ = _downscale(gray, 900)
    mask = ink_mask(small)
    if mask.sum() < 255 * 200:
        return False
    return _projection_score(mask.T) > 1.6 * _projection_score(mask)


def detect_upside_down(gray: np.ndarray) -> bool:
    """Heuristic for Latin script: ascenders are more frequent than descenders.

    For every text line the ink above the x-height band is compared with ink
    below it; an upside-down page has systematically more ink "below".
    """
    small, _ = _downscale(gray, 1400)
    mask = ink_mask(small) > 0
    profile = gaussian_smooth(mask.sum(axis=1).astype(np.float64), 2.0)
    if profile.max(initial=0) <= 0:
        return False
    above_total, below_total = 0.0, 0.0
    for start, end in runs(profile > 0.08 * profile.max()):
        band = profile[start:end]
        if end - start < 6:
            continue
        core = np.flatnonzero(band >= 0.55 * band.max())
        c0, c1 = start + core[0], start + core[-1] + 1
        above_total += float(profile[start:c0].sum())
        below_total += float(profile[c1:end].sum())
    if above_total + below_total < 50:
        return False
    return below_total > 1.35 * above_total


# --------------------------------------------------------------- perspective


def _order_quad(pts: np.ndarray) -> np.ndarray:
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], np.float32)


def find_page_quad(gray: np.ndarray) -> np.ndarray | None:
    """Find the paper sheet in a photo; ``None`` for flatbed-like scans."""
    small, scale = _downscale(gray, 1000)
    blur = cv2.GaussianBlur(small, (5, 5), 0)
    _, bright = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    area_img = small.shape[0] * small.shape[1]
    contour = max(contours, key=cv2.contourArea)
    area = cv2.contourArea(contour)
    if not 0.25 * area_img < area < 0.93 * area_img:
        return None
    approx = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
    if len(approx) != 4 or not cv2.isContourConvex(approx):
        return None
    return _order_quad(approx.reshape(4, 2).astype(np.float32) / scale)


def warp_quad(gray: np.ndarray, quad: np.ndarray) -> np.ndarray:
    tl, tr, br, bl = quad
    width = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    height = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    dst = np.float32([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]])
    matrix = cv2.getPerspectiveTransform(quad, dst)
    return cv2.warpPerspective(gray, matrix, (width, height), flags=cv2.INTER_CUBIC, borderValue=255)


# -------------------------------------------------------------------- deskew


def estimate_skew(gray: np.ndarray, max_angle: float = 8.0) -> float:
    """Skew angle in degrees (positive = text rises to the right) via projection search."""
    small, _ = _downscale(gray, 1200)
    mask = ink_mask(small)
    ys, xs = np.nonzero(mask)
    if len(xs) < 200:
        return 0.0
    if len(xs) > 200_000:
        idx = np.random.default_rng(0).choice(len(xs), 200_000, replace=False)
        xs, ys = xs[idx], ys[idx]
    xs = xs.astype(np.float64) - small.shape[1] / 2
    # sub-pixel dither: without it integer row coordinates alias into the
    # histogram bins at exactly 0° and bias the search towards "no skew"
    ys = ys.astype(np.float64) + np.random.default_rng(1).uniform(0.0, 1.0, size=ys.shape)
    margin = small.shape[1] * math.tan(math.radians(max_angle)) + 2
    edges = np.arange(-margin, small.shape[0] + margin + 1.0, 1.0)

    def score(angle: float) -> float:
        rad = math.radians(angle)
        proj = ys + xs * math.tan(rad)
        hist, _ = np.histogram(proj, bins=edges)
        return float(np.sum(hist.astype(np.float64) ** 2))

    coarse = np.arange(-max_angle, max_angle + 1e-9, 0.5)
    best = max(coarse, key=score)
    fine = np.arange(best - 0.5, best + 0.5 + 1e-9, 0.05)
    return float(max(fine, key=score))


# -------------------------------------------------------------- photometric


def normalize_contrast(gray: np.ndarray) -> np.ndarray:
    """Flatten illumination (divide by estimated background) and stretch contrast."""
    h, w = gray.shape
    k = max(15, (min(h, w) // 30) | 1)
    small, scale = _downscale(gray, 800)
    ks = max(5, int(k * scale) | 1)
    background = cv2.morphologyEx(small, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ks, ks)))
    background = cv2.GaussianBlur(background, (ks, ks), 0)
    background = cv2.resize(background, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    norm = gray.astype(np.float32) / np.maximum(background, 1.0) * 255.0
    norm = np.clip(norm, 0, 255)
    ink_level = float(np.percentile(norm, 0.5))
    if ink_level > 200:  # nearly empty page
        return norm.astype(np.uint8)
    stretched = (norm - ink_level) / max(245.0 - ink_level, 1.0) * 255.0
    return np.clip(stretched, 0, 255).astype(np.uint8)


def denoise(gray: np.ndarray, strength: int, min_speck_area: int = 5) -> np.ndarray:
    """Non-local-means denoising plus removal of tiny isolated specks."""
    out = gray
    if strength > 0:
        out = cv2.fastNlMeansDenoising(gray, None, h=float(strength), templateWindowSize=7, searchWindowSize=21)
    mask = (ink_mask(out) > 0).astype(np.uint8)
    num, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    small = np.flatnonzero(stats[1:, cv2.CC_STAT_AREA] < min_speck_area) + 1
    if small.size:
        specks = np.isin(labels, small)
        out = out.copy()
        out[specks] = 255
    return out


# -------------------------------------------------------------- ruled lines


def remove_ruled_lines(gray: np.ndarray, mode: str = "horizontal") -> tuple[np.ndarray, int]:
    """Remove long notebook lines while preserving handwriting that crosses them.

    Returns:
        ``(image, number_of_removed_lines)``.
    """
    h, w = gray.shape
    mask = ink_mask(gray)
    # light ruled lines are often below the ink threshold — include them explicitly
    light = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV,
                                  max(15, (min(h, w) // 40) | 1), 4)
    candidates = cv2.bitwise_or(mask, light)
    removed = 0
    out = gray.copy()
    directions = [("h", w)] + ([("v", h)] if mode == "grid" else [])
    for direction, extent in directions:
        length = max(40, int(extent * 0.25))
        kernel = np.ones((1, length), np.uint8) if direction == "h" else np.ones((length, 1), np.uint8)
        lines = cv2.morphologyEx(candidates, cv2.MORPH_OPEN, kernel)
        num, labels, stats, _ = cv2.connectedComponentsWithStats(lines, connectivity=8)
        keep = np.zeros(num, bool)
        for i in range(1, num):
            span = stats[i, cv2.CC_STAT_WIDTH] if direction == "h" else stats[i, cv2.CC_STAT_HEIGHT]
            thick = stats[i, cv2.CC_STAT_HEIGHT] if direction == "h" else stats[i, cv2.CC_STAT_WIDTH]
            # only long (≥ 50 % of the page) and thin lines are paper lines
            if span >= 0.5 * extent and thick <= max(4, int(0.012 * (h if direction == "h" else w))):
                keep[i] = True
        if not keep.any():
            continue
        line_mask = keep[labels]
        removed += int(keep.sum())
        thickness = 3
        band_kernel = np.ones((2 * thickness + 1, 1), np.uint8) if direction == "h" else np.ones((1, 2 * thickness + 1), np.uint8)
        band = cv2.dilate(line_mask.astype(np.uint8), band_kernel) > 0
        strokes = (mask > 0) & ~band
        near_kernel = np.ones((2 * thickness + 5, 3), np.uint8) if direction == "h" else np.ones((3, 2 * thickness + 5), np.uint8)
        crossing = cv2.dilate(strokes.astype(np.uint8), near_kernel) > 0
        erase = cv2.dilate(line_mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        erase &= ~crossing
        # printed lines are usually lighter than pen ink: clearly darker pixels
        # on a line (e.g. the bar of "f" or "t" lying on it) are kept
        line_level = float(np.median(gray[line_mask]))
        if line_level > 90:
            erase &= ~(gray < line_level - 45)
        out[erase] = 255
    return out, removed


# ---------------------------------------------------------------- text area


def detect_text_area(gray: np.ndarray, margin: int = 12) -> tuple[int, int, int, int] | None:
    """Bounding box ``(x, y, w, h)`` of handwriting, ignoring scan borders."""
    h, w = gray.shape
    mask = (ink_mask(gray) > 0).astype(np.uint8)
    num, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    boxes = []
    for i in range(1, num):
        x, y, bw, bh, area = stats[i]
        touches = x <= 1 or y <= 1 or x + bw >= w - 1 or y + bh >= h - 1
        huge = bw > 0.8 * w or bh > 0.8 * h
        if touches or huge or area < 4:
            continue
        boxes.append((x, y, x + bw, y + bh))
    if not boxes:
        return None
    arr = np.array(boxes)
    x0, y0 = int(arr[:, 0].min()), int(arr[:, 1].min())
    x1, y1 = int(arr[:, 2].max()), int(arr[:, 3].max())
    x0, y0 = max(0, x0 - margin), max(0, y0 - margin)
    x1, y1 = min(w, x1 + margin), min(h, y1 + margin)
    return x0, y0, x1 - x0, y1 - y0


# -------------------------------------------------------------------- driver


def preprocess_page(image: np.ndarray, settings: PreprocessSettings | None = None) -> PreprocessResult:
    """Run the preprocessing pipeline on a grayscale (or RGB) page."""
    settings = settings or PreprocessSettings()
    if image is None or image.size == 0:
        raise PreprocessingError("Pusty obraz strony.")
    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    gray = np.ascontiguousarray(gray.astype(np.uint8))
    if min(gray.shape) < 32:
        raise PreprocessingError(f"Obraz strony jest za mały ({gray.shape[1]}×{gray.shape[0]} px).")
    steps: dict[str, Any] = {}
    try:
        if settings.rotation:
            gray = rotate_quadrant(gray, settings.rotation)
            steps["rotation"] = settings.rotation
        if settings.perspective == "auto":
            quad = find_page_quad(gray)
            if quad is not None:
                gray = warp_quad(gray, quad)
                steps["perspective"] = quad.round(1).tolist()
        if settings.auto_orient:
            if detect_quarter_turn(gray):
                gray = rotate_quadrant(gray, 90)
                steps["auto_rotation"] = 90
            if detect_upside_down(gray):
                gray = rotate_quadrant(gray, 180)
                steps["auto_rotation"] = (steps.get("auto_rotation", 0) + 180) % 360
        if settings.normalize_contrast:
            gray = normalize_contrast(gray)
            steps["contrast"] = True
        if settings.deskew and settings.max_skew_deg > 0:
            angle = estimate_skew(gray, settings.max_skew_deg)
            if abs(angle) >= 0.1:
                gray = _rotate(gray, -angle)
            steps["skew_deg"] = round(angle, 2)
        if settings.remove_ruled_lines:
            gray, count = remove_ruled_lines(gray, settings.ruled_line_mode)
            steps["ruled_lines_removed"] = count
        if settings.denoise:
            gray = denoise(gray, settings.denoise_strength)
            steps["denoise"] = settings.denoise_strength
        bbox = detect_text_area(gray) if settings.detect_text_area else (0, 0, gray.shape[1], gray.shape[0])
        steps["text_bbox"] = list(bbox) if bbox else None
    except PreprocessingError:
        raise
    except cv2.error as exc:
        raise PreprocessingError(f"Błąd OpenCV podczas przetwarzania strony: {exc}") from exc
    return PreprocessResult(gray, bbox, steps)
