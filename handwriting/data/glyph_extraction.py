"""Glyph extraction from transcribed lines and from single uploaded images.

Automatic extraction from lines works for *printed-style* handwriting where
letters are separated: connected components are grouped into character
blobs (diacritics, dots of i/j and strokes stay with their letter) and, only
if the number of blobs equals the number of characters of the transcription,
blobs are assigned to characters. Joined (cursive) handwriting is reported as
not extractable instead of producing wrong glyphs — for such writing use the
worksheet.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from handwriting.core.charset import DESCENDER_CHARS
from handwriting.core.ink import estimate_metrics
from handwriting.data.preprocessing import ink_mask
from handwriting.utils.images import gray_to_alpha
from handwriting.utils.text import visible_chars


@dataclass
class GlyphCandidate:
    char: str
    alpha: np.ndarray
    baseline: float
    x_height: float
    bbox: tuple[int, int, int, int]


def _blobs(mask: np.ndarray, min_area: int = 4) -> list[tuple[int, int, int, int, list[int]]]:
    num, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    comps = [(int(s[0]), int(s[1]), int(s[0] + s[2]), int(s[1] + s[3]), [i]) for i, s in enumerate(stats) if i and s[4] >= min_area]
    comps.sort(key=lambda c: c[0])
    merged = True
    while merged:
        merged = False
        for i in range(len(comps)):
            for j in range(i + 1, len(comps)):
                a, b = comps[i], comps[j]
                overlap = min(a[2], b[2]) - max(a[0], b[0])
                narrow = max(1, min(a[2] - a[0], b[2] - b[0]))
                if overlap > 0.5 * narrow:
                    comps[i] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]), a[4] + b[4])
                    del comps[j]
                    merged = True
                    break
            if merged:
                break
    comps.sort(key=lambda c: c[0])
    return comps


def extract_glyphs_from_line(line_gray: np.ndarray, transcription: str, baseline: float | None = None,
                             x_height: float | None = None) -> tuple[list[GlyphCandidate], str | None]:
    """Try to cut a transcribed line into per-character glyphs.

    Returns:
        ``(candidates, reason)`` — ``reason`` explains why nothing was extracted.
    """
    chars = visible_chars(transcription)
    if not chars:
        return [], "brak transkrypcji"
    mask = ink_mask(line_gray) > 0
    num, labels, _, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    blobs = _blobs(mask)
    if len(blobs) != len(chars):
        return [], (f"liczba kształtów ({len(blobs)}) różni się od liczby znaków ({len(chars)}) — "
                    "prawdopodobnie pismo łączone; użyj arkusza pisma")
    alpha_full = gray_to_alpha(line_gray)
    if baseline is None or x_height is None:
        baseline, x_height = estimate_metrics(alpha_full, threshold=80)
    candidates = []
    pad = 2
    h, w = line_gray.shape
    for char, (x0, y0, x1, y1, comp_ids) in zip(chars, blobs):
        own = np.isin(labels, comp_ids)
        own = cv2.dilate(own.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        cx0, cy0 = max(0, x0 - pad), max(0, y0 - pad)
        cx1, cy1 = min(w, x1 + pad), min(h, y1 + pad)
        alpha = np.where(own[cy0:cy1, cx0:cx1], alpha_full[cy0:cy1, cx0:cx1], 0).astype(np.uint8)
        candidates.append(GlyphCandidate(char, alpha, float(baseline - cy0), float(x_height), (cx0, cy0, cx1 - cx0, cy1 - cy0)))
    return candidates, None


def glyph_from_image(gray: np.ndarray, char: str, baseline: float | None = None,
                     x_height: float | None = None) -> GlyphCandidate:
    """Build a glyph from a single-character image (manual upload).

    Without an explicit baseline the bottom of the ink is used, except for
    characters with descenders (g, j, p, y, ą…) where 72 % of the ink height is
    assumed. The UI lets the user correct it.
    """
    alpha = gray_to_alpha(gray)
    alpha[alpha < 40] = 0
    ys, xs = np.nonzero(alpha > 60)
    if ys.size == 0:
        raise ValueError("Obraz nie zawiera widocznego znaku.")
    pad = 3
    y0, y1 = max(0, ys.min() - pad), min(alpha.shape[0], ys.max() + 1 + pad)
    x0, x1 = max(0, xs.min() - pad), min(alpha.shape[1], xs.max() + 1 + pad)
    crop = alpha[y0:y1, x0:x1]
    ink_h = float(ys.max() - ys.min() + 1)
    if baseline is None:
        baseline_abs = ys.min() + (0.72 * ink_h if char in DESCENDER_CHARS else ink_h)
    else:
        baseline_abs = baseline
    if x_height is None:
        x_height = ink_h * (0.5 if char.isupper() or char.isdigit() or char in "bdfhklłt" else 0.72 if char in DESCENDER_CHARS else 1.0)
        x_height = max(x_height, 1.0)
    return GlyphCandidate(char, crop, float(baseline_abs - y0), float(x_height), (int(x0), int(y0), int(x1 - x0), int(y1 - y0)))
