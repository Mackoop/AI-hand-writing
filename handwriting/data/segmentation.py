"""Line and word segmentation of preprocessed pages.

Lines: ink connected components are assigned to text lines found as peaks of
the smoothed horizontal projection profile. Assigning *components* (instead
of cutting rectangles) keeps descenders, ascenders and Polish diacritics with
the correct line; pixels of neighbouring lines are whitened in the crop.

Words: gaps between ink columns are ranked; when the transcription is known,
the ``n-1`` widest gaps become word boundaries and the split is marked as
*confident* only if those gaps are clearly wider than the remaining ones.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import cv2
import numpy as np

from handwriting.core.config import SegmentationSettings
from handwriting.core.errors import SegmentationError
from handwriting.core.ink import estimate_metrics
from handwriting.data.preprocessing import ink_mask
from handwriting.utils.arrays import gaussian_smooth, runs

log = logging.getLogger(__name__)


@dataclass
class LineSegment:
    """A text line cut from a page."""

    bbox: tuple[int, int, int, int]  # x, y, w, h in page coordinates
    image: np.ndarray  # grayscale crop (other lines whitened)
    baseline: float  # y inside the crop
    x_height: float
    components: int


@dataclass
class WordSegment:
    bbox: tuple[int, int, int, int]  # x, y, w, h inside the line crop
    image: np.ndarray


def _components(mask: np.ndarray, min_area: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    num, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    valid = np.flatnonzero(stats[:, cv2.CC_STAT_AREA] >= max(1, min_area))
    valid = valid[valid != 0]
    return labels, stats[valid], valid


def segment_lines(gray: np.ndarray, text_bbox: tuple[int, int, int, int] | None = None,
                  settings: SegmentationSettings | None = None) -> list[LineSegment]:
    """Split a page into text lines (top to bottom)."""
    settings = settings or SegmentationSettings()
    h, w = gray.shape
    x0, y0, bw, bh = text_bbox or (0, 0, w, h)
    region = gray[y0 : y0 + bh, x0 : x0 + bw]
    if region.size == 0:
        return []
    mask = ink_mask(region)
    labels, stats, ids = _components(mask, settings.min_component_area)
    if len(ids) == 0:
        return []
    heights = stats[:, cv2.CC_STAT_HEIGHT].astype(np.float64)
    tops = stats[:, cv2.CC_STAT_TOP].astype(np.float64)
    med_h = float(np.median(heights[heights >= max(3, settings.min_line_height_px * 0.3)])) if (heights >= 3).any() else float(np.median(heights))
    med_h = max(med_h, float(settings.min_line_height_px) * 0.5)

    # projection of "letter-like" components (ignores dots and long strokes spanning lines)
    profile = np.zeros(region.shape[0], np.float64)
    letter_like = (heights >= 0.35 * med_h) & (heights <= 2.5 * med_h)
    for (top, height, area), ok in zip(zip(tops, heights, stats[:, cv2.CC_STAT_AREA]), letter_like):
        if ok:
            profile[int(top) : int(top + height)] += area / max(height, 1)
    if profile.max(initial=0) <= 0:
        profile = mask.sum(axis=1).astype(np.float64)
    smooth = gaussian_smooth(profile, max(1.0, 0.35 * med_h))
    centers = _find_peaks(smooth, min_distance=max(3, int(0.9 * med_h)), rel_height=0.12)
    centers = _merge_shallow(smooth, centers)
    if not centers:
        raise SegmentationError("Nie znaleziono linii tekstu na stronie.")
    centers_arr = np.array(centers, np.float64)

    # assign components to nearest line centre (by vertical centre / overlap)
    assign = np.empty(len(ids), np.int64)
    for k, (top, height) in enumerate(zip(tops, heights)):
        span = np.arange(int(top), int(top + height))
        if height > 1.6 * med_h:  # tall component: line with most overlap of its core
            inside = [np.sum(np.abs(span - c) < 0.5 * med_h) for c in centers_arr]
            assign[k] = int(np.argmax(inside))
        else:
            assign[k] = int(np.argmin(np.abs(centers_arr - (top + height / 2))))
    # small marks only (dots/diacritics) forming their own "line" are merged into neighbours
    for line_index in range(len(centers)):
        members = np.flatnonzero(assign == line_index)
        if members.size and np.all(heights[members] < 0.45 * med_h):
            others = [i for i in range(len(centers)) if i != line_index and np.any(assign == i)]
            if others:
                nearest = min(others, key=lambda i: abs(centers[i] - centers[line_index]))
                assign[members] = nearest

    lines: list[LineSegment] = []
    pad = settings.line_padding_px
    for line_index in range(len(centers)):
        members = np.flatnonzero(assign == line_index)
        if members.size == 0:
            continue
        s = stats[members]
        lx0 = int(s[:, cv2.CC_STAT_LEFT].min())
        ly0 = int(s[:, cv2.CC_STAT_TOP].min())
        lx1 = int((s[:, cv2.CC_STAT_LEFT] + s[:, cv2.CC_STAT_WIDTH]).max())
        ly1 = int((s[:, cv2.CC_STAT_TOP] + s[:, cv2.CC_STAT_HEIGHT]).max())
        if ly1 - ly0 < settings.min_line_height_px * 0.5 and lx1 - lx0 < settings.min_line_height_px:
            continue
        cx0, cy0 = max(0, lx0 - pad), max(0, ly0 - pad)
        cx1, cy1 = min(region.shape[1], lx1 + pad), min(region.shape[0], ly1 + pad)
        crop = region[cy0:cy1, cx0:cx1].copy()
        own = np.isin(labels[cy0:cy1, cx0:cx1], ids[members])
        foreign = (labels[cy0:cy1, cx0:cx1] > 0) & ~own
        if foreign.any():
            foreign = cv2.dilate(foreign.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            foreign &= ~cv2.dilate(own.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
            crop[foreign] = 255
        alpha = 255 - crop
        baseline, x_height = estimate_metrics(alpha, threshold=80)
        lines.append(LineSegment((x0 + cx0, y0 + cy0, cx1 - cx0, cy1 - cy0), crop, baseline, x_height, int(members.size)))
    lines.sort(key=lambda seg: (seg.bbox[1] + seg.baseline, seg.bbox[0]))
    return lines


def _find_peaks(signal: np.ndarray, min_distance: int, rel_height: float) -> list[int]:
    if signal.size < 3:
        return []
    threshold = rel_height * float(signal.max())
    candidates = np.flatnonzero((signal[1:-1] >= signal[:-2]) & (signal[1:-1] > signal[2:]) & (signal[1:-1] > threshold)) + 1
    chosen: list[int] = []
    for idx in sorted(candidates, key=lambda i: -signal[i]):
        if all(abs(idx - c) >= min_distance for c in chosen):
            chosen.append(int(idx))
    return sorted(chosen)


def _merge_shallow(signal: np.ndarray, peaks: list[int], ratio: float = 0.7) -> list[int]:
    """Merge neighbouring peaks separated by a shallow valley (same line)."""
    merged = list(peaks)
    changed = True
    while changed and len(merged) > 1:
        changed = False
        for i in range(len(merged) - 1):
            a, b = merged[i], merged[i + 1]
            valley = float(signal[a : b + 1].min())
            if valley > ratio * min(signal[a], signal[b]):
                keep = a if signal[a] >= signal[b] else b
                merged[i : i + 2] = [keep]
                changed = True
                break
    return merged


def segment_words(line_gray: np.ndarray, expected_words: int | None = None, x_height: float | None = None,
                  gap_factor: float = 0.45) -> tuple[list[WordSegment], bool]:
    """Split a line crop into words.

    Args:
        line_gray: grayscale line crop.
        expected_words: number of words in the transcription (improves the split).
        x_height: estimated x-height (for the gap threshold).
        gap_factor: minimum word gap relative to x-height when the count is unknown.

    Returns:
        ``(segments, confident)``. ``confident`` is ``True`` only when the number
        of segments matches ``expected_words`` and boundaries are unambiguous.
    """
    columns = _ink_columns(line_gray)
    if columns is None:
        return [], False
    mask, first, last = columns
    if x_height is None:
        _, x_height = estimate_metrics(255 - line_gray, threshold=80)
    gaps = _gaps(mask, first, last)
    widths = np.array([e - s for s, e in gaps], np.float64)
    confident = False
    if expected_words is not None and expected_words >= 1:
        need = expected_words - 1
        if need == 0:
            boundaries: list[tuple[int, int]] = []
            confident = True
        elif len(gaps) >= need:
            order = np.argsort(-widths)
            chosen = sorted(order[:need].tolist())
            boundaries = [gaps[i] for i in chosen]
            smallest_chosen = widths[order[need - 1]]
            largest_rest = widths[order[need]] if len(gaps) > need else 0.0
            confident = smallest_chosen >= max(0.18 * x_height, 1.3 * largest_rest, 2.0)
        else:
            boundaries = [g for g, wd in zip(gaps, widths) if wd >= gap_factor * x_height]
    else:
        boundaries = [g for g, wd in zip(gaps, widths) if wd >= gap_factor * x_height]
    segments = _cut(line_gray, mask, first, last, boundaries)
    if expected_words is not None and len(segments) != expected_words:
        confident = False
    return segments, confident


WORD_PAD = 3  # px of margin kept around each word crop


def word_gaps(line_gray: np.ndarray) -> list[tuple[int, int]]:
    """Blank column runs between the first and the last ink column of a line.

    These are the only places where a line can be cut into words; the automatic
    split picks the widest ones, :func:`segment_words_at` cuts at chosen ones.
    """
    columns = _ink_columns(line_gray)
    return _gaps(*columns) if columns is not None else []


def segment_words_at(line_gray: np.ndarray, boundaries: list[tuple[int, int]]) -> list[WordSegment]:
    """Cut a line into words at the given blank column runs (manual word split)."""
    columns = _ink_columns(line_gray)
    if columns is None:
        return []
    mask, first, last = columns
    return _cut(line_gray, mask, first, last, sorted(boundaries))


def gaps_between_words(gaps: list[tuple[int, int]], word_bboxes: list[tuple[int, int, int, int]]) -> list[int]:
    """Indices of ``gaps`` that separate the given word crops (inverse of :func:`segment_words_at`)."""
    inner = [(x + WORD_PAD, x + w - WORD_PAD) for x, _, w, _ in word_bboxes]
    chosen = []
    for i, (start, end) in enumerate(gaps):
        middle = (start + end) / 2
        if len(inner) > 1 and not any(a <= middle < b for a, b in inner):
            chosen.append(i)
    return chosen


def _ink_columns(line_gray: np.ndarray) -> tuple[np.ndarray, int, int] | None:
    mask = ink_mask(line_gray) > 0
    cols = mask.any(axis=0)
    if not cols.any():
        return None
    return mask, int(np.argmax(cols)), len(cols) - int(np.argmax(cols[::-1]))


def _gaps(mask: np.ndarray, first: int, last: int) -> list[tuple[int, int]]:
    cols = mask.any(axis=0)
    return [(s + first, e + first) for s, e in runs(~cols[first:last])]


def _cut(line_gray: np.ndarray, mask: np.ndarray, first: int, last: int,
         boundaries: list[tuple[int, int]]) -> list[WordSegment]:
    edges = [first] + [v for g in boundaries for v in g] + [last]
    segments = []
    for start, end in zip(edges[0::2], edges[1::2]):
        if end - start <= 0:
            continue
        sub = mask[:, start:end]
        rows = np.flatnonzero(sub.any(axis=1))
        if rows.size == 0:
            continue
        y0, y1 = max(0, rows[0] - WORD_PAD), min(line_gray.shape[0], rows[-1] + 1 + WORD_PAD)
        x0, x1 = max(0, start - WORD_PAD), min(line_gray.shape[1], end + WORD_PAD)
        segments.append(WordSegment((x0, y0, x1 - x0, y1 - y0), line_gray[y0:y1, x0:x1].copy()))
    return segments
