"""Reading scanned, filled worksheets (see :mod:`handwriting.data.template_sheet`).

Steps: find the four corner markers → perspective-warp the page to a
canonical 10 px/mm image → decode the page code (sheet id + page number) →
cut every character cell and writing line using the stored layout.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from handwriting.core.errors import DataImportError
from handwriting.data.preprocessing import normalize_contrast
from handwriting.data.template_sheet import (
    CODE_BITS,
    MARKER_CENTERS,
    MARKER_SIZE,
    PAGE_H,
    PAGE_W,
    code_cells,
    decode_page_code,
)

log = logging.getLogger(__name__)

CANON_PX_PER_MM = 10.0
INSET_MM = 0.9
GUIDE_LEVEL = 188  # pixels lighter than this are paper/printed guides
INK_LEVEL = 70


@dataclass
class ExtractedGlyph:
    char: str
    alpha: np.ndarray  # uint8, 255 = ink
    baseline: float
    x_height: float
    suspicious: bool = False
    reason: str = ""


@dataclass
class ExtractedLine:
    kind: str  # text | math
    text: str
    image: np.ndarray  # grayscale crop, white paper
    baseline: float
    x_height: float
    bbox: tuple[int, int, int, int] = (0, 0, 0, 0)  # in the canonical (warped) page


@dataclass
class SheetReadResult:
    sheet_id: int
    page_index: int
    warped: np.ndarray
    glyphs: list[ExtractedGlyph] = field(default_factory=list)
    lines: list[ExtractedLine] = field(default_factory=list)
    empty_cells: int = 0
    warnings: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ markers


def find_markers(gray: np.ndarray) -> np.ndarray | None:
    """Locate the four corner markers (TL, TR, BR, BL) in image pixels."""
    h, w = gray.shape
    scale = min(1.0, 1600 / max(h, w))
    small = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else gray
    sh, sw = small.shape
    _, binary = cv2.threshold(cv2.GaussianBlur(small, (3, 3), 0), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    px_per_mm = min(sw / PAGE_W, sh / PAGE_H)
    expected = MARKER_SIZE * px_per_mm
    candidates = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        if not (0.45 * expected <= bw <= 2.2 * expected and 0.45 * expected <= bh <= 2.2 * expected):
            continue
        if not 0.7 <= bw / max(bh, 1) <= 1.4:
            continue
        area = cv2.contourArea(contour)
        if area / max(bw * bh, 1) < 0.8:
            continue
        m = cv2.moments(contour)
        if m["m00"] == 0:
            continue
        candidates.append((m["m10"] / m["m00"], m["m01"] / m["m00"]))
    if len(candidates) < 4:
        return None
    corners = [(0, 0), (sw, 0), (sw, sh), (0, sh)]
    diag = float(np.hypot(sw, sh))
    chosen = []
    for cx, cy in corners:
        best = min(candidates, key=lambda c: (c[0] - cx) ** 2 + (c[1] - cy) ** 2)
        if np.hypot(best[0] - cx, best[1] - cy) > 0.3 * diag:
            return None
        chosen.append(best)
    if len({(round(a), round(b)) for a, b in chosen}) != 4:
        return None
    pts = np.array(chosen, np.float32) / scale
    return _refine(gray, pts, expected / scale)


def _refine(gray: np.ndarray, pts: np.ndarray, side: float) -> np.ndarray:
    """Refine marker centres at full resolution (centroid of dark pixels)."""
    refined = []
    r = int(side)
    for x, y in pts:
        x0, y0 = max(0, int(x) - r), max(0, int(y) - r)
        win = gray[y0 : int(y) + r, x0 : int(x) + r]
        if win.size == 0:
            refined.append((x, y))
            continue
        _, mask = cv2.threshold(win, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        num, labels, stats, cents = cv2.connectedComponentsWithStats(mask)
        if num <= 1:
            refined.append((x, y))
            continue
        k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        refined.append((x0 + cents[k][0], y0 + cents[k][1]))
    return np.array(refined, np.float32)


def warp_to_canonical(gray: np.ndarray, markers: np.ndarray, px_per_mm: float = CANON_PX_PER_MM) -> np.ndarray:
    dst = np.array(MARKER_CENTERS, np.float32) * px_per_mm
    matrix = cv2.getPerspectiveTransform(markers.astype(np.float32), dst)
    size = (int(PAGE_W * px_per_mm), int(PAGE_H * px_per_mm))
    return cv2.warpPerspective(gray, matrix, size, flags=cv2.INTER_CUBIC, borderValue=255)


def read_code(warped: np.ndarray, px_per_mm: float = CANON_PX_PER_MM) -> tuple[int, int] | None:
    bits = []
    for x, y, w, h in code_cells():
        cx0, cy0 = int((x + 0.25 * w) * px_per_mm), int((y + 0.25 * h) * px_per_mm)
        cx1, cy1 = int((x + 0.75 * w) * px_per_mm), int((y + 0.75 * h) * px_per_mm)
        bits.append(1 if float(warped[cy0:cy1, cx0:cx1].mean()) < 110 else 0)
    if len(bits) != CODE_BITS:
        return None
    return decode_page_code(bits)


def detect_sheet(gray: np.ndarray) -> tuple[np.ndarray, int, int] | None:
    """Return ``(warped, sheet_id, page_index)`` when the image is a worksheet."""
    markers = find_markers(gray)
    if markers is None:
        return None
    warped = warp_to_canonical(gray, markers)
    code = read_code(warped)
    if code is None:
        return None
    return warped, code[0], code[1]


# ----------------------------------------------------------------- cutting


def _crop_box(box: list[float]) -> tuple[int, int, int, int]:
    x, y, w, h = box
    s = CANON_PX_PER_MM
    x0, y0 = int(round((x + INSET_MM) * s)), int(round((y + INSET_MM) * s))
    x1, y1 = int(round((x + w - INSET_MM) * s)), int(round((y + h - INSET_MM) * s))
    return x0, y0, x1, y1


def _crop_mm(img: np.ndarray, box: list[float]) -> tuple[np.ndarray, float]:
    x0, y0, x1, y1 = _crop_box(box)
    return img[y0:y1, x0:x1], y0 / CANON_PX_PER_MM


def _ink_alpha(crop: np.ndarray) -> np.ndarray:
    g = crop.astype(np.float32)
    alpha = np.clip((GUIDE_LEVEL - g) / (GUIDE_LEVEL - INK_LEVEL), 0.0, 1.0)
    alpha[alpha < 0.22] = 0.0
    alpha = (alpha * 255).astype(np.uint8)
    mask = (alpha > 60).astype(np.uint8)
    num, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    h, w = alpha.shape
    for i in range(1, num):
        x, y, bw, bh, area = stats[i]
        border = x == 0 or y == 0 or x + bw >= w or y + bh >= h
        line_like = (bh <= 4 and bw > 0.4 * w) or (bw <= 4 and bh > 0.4 * h)
        if area < 6 or (border and line_like):
            alpha[labels == i] = 0
    return alpha


def extract_cell(warped: np.ndarray, cell: dict[str, Any]) -> ExtractedGlyph | None:
    """Cut one character cell; ``None`` if the cell is empty."""
    crop, top_mm = _crop_mm(warped, cell["box"])
    alpha = _ink_alpha(crop)
    if int((alpha > 128).sum()) < 20:
        return None
    ys, xs = np.nonzero(alpha > 40)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    h, w = alpha.shape
    touches = y0 == 0 or x0 == 0 or y1 >= h or x1 >= w
    pad = 3
    ty0, tx0 = max(0, y0 - pad), max(0, x0 - pad)
    trimmed = alpha[ty0 : min(h, y1 + pad), tx0 : min(w, x1 + pad)]
    s = CANON_PX_PER_MM
    baseline = (cell["baseline"] - top_mm) * s - ty0
    x_height = (cell["baseline"] - cell["xheight"]) * s
    reason = "znak dotyka krawędzi ramki (mógł zostać przycięty)" if touches else ""
    return ExtractedGlyph(cell["char"], trimmed, float(baseline), float(x_height), touches, reason)


def extract_line(warped: np.ndarray, line: dict[str, Any]) -> ExtractedLine | None:
    crop, top_mm = _crop_mm(warped, line["box"])
    alpha = _ink_alpha(crop)
    if int((alpha > 128).sum()) < 40:
        return None
    image = np.where(alpha > 0, crop, 255).astype(np.uint8)
    s = CANON_PX_PER_MM
    baseline = (line["baseline"] - top_mm) * s
    x0, y0, x1, y1 = _crop_box(line["box"])
    return ExtractedLine(line["type"], line["text"], image, float(baseline), 4.0 * s, (x0, y0, x1 - x0, y1 - y0))


def read_sheet(gray: np.ndarray, layout_lookup: Callable[[int], dict[str, Any] | None]) -> SheetReadResult:
    """Read a filled worksheet page.

    Raises:
        DataImportError: markers/code not found or unknown sheet id.
    """
    detected = detect_sheet(gray)
    if detected is None:
        raise DataImportError("Nie rozpoznano arkusza pisma (brak czarnych znaczników lub nieczytelny kod strony).",
                              hint="Zeskanuj całą kartkę z widocznymi czterema kwadratami w rogach.")
    warped, sheet_id, page_index = detected
    layout = layout_lookup(sheet_id)
    if layout is None:
        raise DataImportError(f"Arkusz nr {sheet_id} nie jest zarejestrowany w tej instalacji.",
                              hint="Arkusz trzeba wygenerować w tej samej aplikacji (baza data/handwriting.db).")
    if page_index >= len(layout["pages"]):
        raise DataImportError(f"Arkusz {sheet_id}: nieznana strona {page_index + 1}.")
    warped = normalize_contrast(warped)
    page = layout["pages"][page_index]
    result = SheetReadResult(sheet_id, page_index, warped)
    for cell in page["cells"]:
        glyph = extract_cell(warped, cell)
        if glyph is None:
            result.empty_cells += 1
        else:
            result.glyphs.append(glyph)
    for line in page["lines"]:
        extracted = extract_line(warped, line)
        if extracted is not None:
            result.lines.append(extracted)
    log.info("Arkusz %s str. %s: %d glifów, %d pustych pól, %d linii", sheet_id, page_index + 1,
             len(result.glyphs), result.empty_cells, len(result.lines))
    return result
