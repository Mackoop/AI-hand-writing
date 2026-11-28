"""Drawing glyph variants directly in the app (iPad / Apple Pencil) and editing the library.

The glyph canvas is split into vertical cells; every cell holds one variant of
the chosen character, so one save adds several variants. The glyph images are
rendered on the server from the strokes, not from the canvas screenshot:

* the baseline and x-height come from the canvas guide lines, so they are
  exact (scanned and cut glyphs only have estimates);
* the pen width is matched to the rest of the profile's library and pressure
  changes it only a little, so a letter drawn with a thin iPad stroke does not
  stand out on a generated page.

The raw timed/pressure strokes are kept next to the images, as in the iPad
studio, for future online-handwriting models.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from handwriting.core.charset import CATEGORIES
from handwriting.core.context import AppContext
from handwriting.core.errors import DataImportError
from handwriting.data.glyph_extraction import GlyphCandidate
from handwriting.data.guided_capture import SENTENCES, WORDS, GuidedCaptureService
from handwriting.data.repository import Glyph
from handwriting.utils.fs import atomic_write_text, new_id
from handwriting.utils.images import save_png

CANVAS_SOURCE = "canvas"
GLYPH_X_HEIGHT = 48.0  # x-height (px) of stored drawn glyphs; worksheet glyphs use ~40
DEFAULT_PEN_WIDTH = 0.11  # pen width × x-height when the library has no reference yet
PRESSURE_EFFECT = 0.35  # relative width change per unit of pressure around p = 0.5
INK_INTENSITY = 245
MAX_CELLS = 8
GLYPH_STATUSES = ("approved", "pending", "rejected")
# Usable variants worth having per character category (see core.charset.CATEGORIES).
GLYPH_TARGETS = {"lower": 3, "digits": 3}
DEFAULT_GLYPH_TARGET = 2
_SUPERSAMPLE = 4


@dataclass(frozen=True)
class CanvasGuides:
    """Guide lines of the first canvas row, in CSS pixels."""

    baseline: float
    x_height: float

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "CanvasGuides":
        rows = payload.get("guides")
        try:
            row = rows[0]
            baseline, x_line = float(row["baseline"]), float(row["xLine"])
        except (TypeError, KeyError, IndexError, ValueError) as exc:
            raise DataImportError("Płótno nie przekazało położenia linii pomocniczych.",
                                  hint="Odśwież stronę (starsza wersja płótna).") from exc
        if not math.isfinite(baseline) or not math.isfinite(x_line) or baseline - x_line < 4:
            raise DataImportError("Nieprawidłowe linie pomocnicze płótna.")
        return cls(baseline, baseline - x_line)


@dataclass(frozen=True)
class GlyphNeed:
    """A character that has fewer usable variants than recommended."""

    char: str
    usable: int
    target: int


# ------------------------------------------------------------------ rendering


def _pressure_factor(pressure: float) -> float:
    return 1.0 + PRESSURE_EFFECT * (float(pressure) - 0.5)


def split_cells(strokes: list[dict[str, Any]], width: float, cells: int) -> list[list[dict[str, Any]]]:
    """Group strokes by the cell that contains the centre of their bounding box."""
    cells = max(1, cells)
    groups: list[list[dict[str, Any]]] = [[] for _ in range(cells)]
    cell_width = max(float(width), 1.0) / cells
    for stroke in strokes:
        xs = [p["x"] for p in stroke["points"]]
        if not xs:
            continue
        centre = (min(xs) + max(xs)) / 2.0
        groups[int(np.clip(centre // cell_width, 0, cells - 1))].append(stroke)
    return groups


def render_glyph(char: str, strokes: list[dict[str, Any]], guides: CanvasGuides, pen_width: float,
                 x_height: float = GLYPH_X_HEIGHT) -> GlyphCandidate:
    """Render the strokes of one cell as a glyph standing on the canvas baseline.

    Args:
        pen_width: nominal pen width × x-height.
        x_height: x-height of the output image in pixels.
    """
    scale = x_height / guides.x_height
    pen = max(1.0, pen_width * x_height)
    pts = np.array([(p["x"], p["y"]) for s in strokes for p in s["points"]], np.float64) * scale
    if pts.size == 0:
        raise DataImportError(f"Brak pociągnięć dla znaku „{char}”.")
    margin = pen + 3.0
    x0, y0 = pts.min(axis=0) - margin
    x1, y1 = pts.max(axis=0) + margin
    w, h = int(math.ceil(x1 - x0)) + 1, int(math.ceil(y1 - y0)) + 1
    big = np.zeros((h * _SUPERSAMPLE, w * _SUPERSAMPLE), np.uint8)

    def at(p: dict[str, Any]) -> tuple[int, int]:
        return (int(round((p["x"] * scale - x0) * _SUPERSAMPLE)), int(round((p["y"] * scale - y0) * _SUPERSAMPLE)))

    for stroke in strokes:
        points = stroke["points"]
        if not points:
            continue
        first = max(1, int(round(pen * _pressure_factor(points[0]["p"]) * _SUPERSAMPLE)))
        cv2.circle(big, at(points[0]), max(1, first // 2), 255, -1, cv2.LINE_AA)
        for a, b in zip(points, points[1:]):
            thickness = max(1, int(round(pen * _pressure_factor((a["p"] + b["p"]) / 2) * _SUPERSAMPLE)))
            cv2.line(big, at(a), at(b), 255, thickness, cv2.LINE_AA)
            cv2.circle(big, at(b), max(1, thickness // 2), 255, -1, cv2.LINE_AA)
    alpha = cv2.resize(big, (w, h), interpolation=cv2.INTER_AREA)
    alpha = (alpha.astype(np.float32) * (INK_INTENSITY / 255.0)).astype(np.uint8)
    bbox = (int(x0 / scale), int(y0 / scale), int(math.ceil(w / scale)), int(math.ceil(h / scale)))
    return GlyphCandidate(char, alpha, float(guides.baseline * scale - y0), float(x_height), bbox)


# ------------------------------------------------------------------ library status


def glyph_needs(usable: dict[str, int], categories: list[str] | None = None) -> list[GlyphNeed]:
    """Characters below their recommended number of usable variants, most urgent first."""
    needs: list[tuple[tuple, GlyphNeed]] = []
    seen: set[str] = set()
    for order, cat in enumerate(CATEGORIES):
        if categories is not None and cat.key not in categories:
            continue
        target = GLYPH_TARGETS.get(cat.key, DEFAULT_GLYPH_TARGET)
        for pos, ch in enumerate(cat.chars):
            if ch in seen:
                continue
            seen.add(ch)
            have = usable.get(ch, 0)
            if have < target:
                needs.append(((have > 0, have / target, order, pos), GlyphNeed(ch, have, target)))
    return [need for _, need in sorted(needs, key=lambda item: item[0])]


def library_signature(ctx: AppContext, profile_id: str) -> str:
    """Changes whenever a glyph of the profile is added, removed or edited."""
    rows = ctx.db.query("SELECT id, char, baseline, x_height, status FROM glyphs WHERE profile_id = ? ORDER BY id",
                        (profile_id,))
    text = repr([(r["id"], r["char"], r["baseline"], r["x_height"], r["status"]) for r in rows])
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def preview_text(char: str, limit: int = 3) -> str:
    """Sample text containing ``char`` for previewing a glyph in context."""
    if char.isalpha():
        lower = char.lower()
        words = [w for w in WORDS if lower in w.lower()][:limit]
        if char.isupper():
            words = [w[:1].upper() + w[1:] for w in words if w.lower().startswith(lower)] or \
                    [char + w for w in ("ala", "ula", "ewa")]
        if words:
            return " ".join(words)
    sentence = next((s for s in SENTENCES if char in s), None)
    return sentence or f"{char} a{char}b {char}{char}{char}"


# ------------------------------------------------------------------ service


class GlyphCaptureService:
    """Adds drawn glyph variants to a profile and edits existing ones."""

    MAX_POINTS = 60_000

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.repo = ctx.repo

    @staticmethod
    def _check_char(char: str) -> str:
        if not isinstance(char, str) or len(char) != 1 or char.isspace():
            raise DataImportError("Podaj dokładnie jeden znak (bez spacji).")
        return char

    def save(self, profile_id: str, char: str, payload: dict[str, Any],
             pen_width: float | None = None) -> list[Glyph]:
        """Store one approved glyph per non-empty canvas cell.

        Args:
            pen_width: pen width × x-height for rendering; ``None`` = median of the library.
        """
        self.ctx.profiles.get(profile_id)
        char = self._check_char(char)
        strokes = [s for s in GuidedCaptureService._sanitize_strokes(payload.get("strokes") or []) if s["points"]]
        points = sum(len(s["points"]) for s in strokes)
        if points == 0:
            raise DataImportError("Płótno jest puste — napisz znak przed zapisem.")
        if points > self.MAX_POINTS:
            raise DataImportError("Zapis ma zbyt wiele punktów; wyczyść płótno i napisz znaki ponownie.")
        guides = CanvasGuides.from_payload(payload)
        try:
            cells = int(payload.get("cells") or 1)
            width = float(payload.get("width") or 0)
        except (TypeError, ValueError) as exc:
            raise DataImportError("Nieprawidłowy rozmiar płótna.") from exc
        if not 1 <= cells <= MAX_CELLS or width <= 0:
            raise DataImportError("Nieprawidłowy podział płótna na komórki.")
        pen = pen_width if pen_width is not None else self.library_pen_width(profile_id)
        groups = [g for g in split_cells(strokes, width, cells) if g]

        paths = self.ctx.workspace.profile_paths(profile_id).ensure()
        key = new_id("glyphcap")
        record = {"version": 1, "char": char, "cells": cells, "canvas": {"width": width, "height": payload.get("height", 0)},
                  "guides": {"baseline": guides.baseline, "x_height": guides.x_height},
                  "duration_ms": payload.get("duration_ms", 0), "strokes": strokes}
        raw_path = paths.captures / f"{key}.json"
        atomic_write_text(raw_path, json.dumps(record, ensure_ascii=False, separators=(",", ":")))
        saved: list[Glyph] = []
        try:
            for index, group in enumerate(groups):
                cand = render_glyph(char, group, guides, pen)
                path = paths.glyphs / f"{new_id('g')}.png"
                save_png(cand.alpha, path)
                saved.append(self.repo.add_glyph(profile_id, char, path, cand.alpha.shape[1], cand.alpha.shape[0],
                                                 cand.baseline, cand.x_height, source=CANVAS_SOURCE,
                                                 source_ref=f"{key}:{index}", status="approved"))
        except Exception:
            for glyph in saved:
                self.repo.delete_glyph(glyph.id)
            raw_path.unlink(missing_ok=True)
            raise
        return saved

    def library_pen_width(self, profile_id: str) -> float:
        """Median pen width (× x-height) of the profile's approved glyphs."""
        from handwriting.generation.glyph_library import GlyphLibrary

        library = GlyphLibrary.from_repository(self.repo, profile_id)
        if len(library) < 3:
            return DEFAULT_PEN_WIDTH
        report = library.harmonized().report
        return report.stroke_width if report is not None and report.stroke_width > 0 else DEFAULT_PEN_WIDTH

    def edit(self, glyph_id: str, *, char: str | None = None, baseline: float | None = None,
             x_height: float | None = None, status: str | None = None) -> Glyph:
        """Change the label, metrics or status of a glyph variant."""
        glyph = self.repo.get_glyph(glyph_id)
        values: dict[str, Any] = {}
        if char is not None and char != glyph.char:
            values["char"] = self._check_char(char)
        if baseline is not None:
            if not -glyph.height <= baseline <= 2 * glyph.height:
                raise DataImportError("Linia bazowa jest poza obrazem znaku.")
            values["baseline"] = float(baseline)
        if x_height is not None:
            if not 1.0 <= x_height <= 4 * max(glyph.height, 1):
                raise DataImportError("Nieprawidłowa wysokość małej litery (x-height).")
            values["x_height"] = float(x_height)
        if status is not None:
            if status not in GLYPH_STATUSES:
                raise DataImportError(f"Nieznany status glifu: {status}")
            values["status"] = status
        if values:
            self.repo.update_glyph(glyph_id, **values)
        return self.repo.get_glyph(glyph_id)
