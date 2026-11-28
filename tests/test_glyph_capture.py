"""Drawing glyphs on the canvas (iPad studio) and editing glyph variants."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from handwriting.core.errors import DataImportError
from handwriting.data.glyph_capture import (
    CANVAS_SOURCE,
    GLYPH_X_HEIGHT,
    GlyphCaptureService,
    glyph_needs,
    preview_text,
    split_cells,
)
from handwriting.generation.glyph_library import GlyphLibrary
from handwriting.utils.images import load_gray

BASE, XH = 200.0, 64.0
GUIDES = [{"cap": BASE - 1.6 * XH, "xLine": BASE - XH, "baseline": BASE, "descender": BASE + 0.7 * XH}]


def _stroke(points):
    return {"pointer": "pen", "width": 3.5, "points": [{"x": x, "y": y, "p": 0.5, "t": i} for i, (x, y) in enumerate(points)]}


def _circle(cx, cy, r):
    return _stroke([(cx + r * math.cos(a), cy + r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 40)])


def _payload(strokes, cells=3, width=900):
    return {"token": "t", "width": width, "height": 320, "cells": cells, "guides": GUIDES, "strokes": strokes}


def _ink_rows(alpha):
    rows = np.flatnonzero((alpha > 60).any(axis=1))
    return rows.min(), rows.max() + 1


def test_canvas_cells_become_glyphs_standing_on_the_guides(ctx, profile):
    strokes = [
        _circle(150, BASE - XH / 2, XH / 2 - 3),  # cell 1: an "o" between x-line and baseline
        _circle(750, BASE - XH / 2, XH / 2 - 3),  # cell 3 (cell 2 left empty)
    ]
    glyphs = GlyphCaptureService(ctx).save(profile.id, "o", _payload(strokes), pen_width=0.1)
    assert len(glyphs) == 2
    for glyph in glyphs:
        assert glyph.source == CANVAS_SOURCE and glyph.status == "approved" and glyph.char == "o"
        assert glyph.x_height == pytest.approx(GLYPH_X_HEIGHT)
        top, bottom = _ink_rows(load_gray(ctx.workspace.abs(glyph.image_path)))
        assert abs(bottom - glyph.baseline) <= 4  # ink ends on the baseline (± half the pen)
        assert abs((glyph.baseline - top) - GLYPH_X_HEIGHT) <= 5  # and reaches the x-height line
    raw = ctx.workspace.profile_paths(profile.id).captures / f"{glyphs[0].source_ref.split(':')[0]}.json"
    record = json.loads(raw.read_text(encoding="utf-8"))
    assert record["char"] == "o" and len(record["strokes"]) == 2
    library = GlyphLibrary.from_repository(ctx.repo, profile.id)
    assert len(library.variants("o")) == 2


def test_strokes_are_assigned_to_cells_by_their_centre():
    dot = _stroke([(151, 100)])
    crossing = _stroke([(280, 150), (320, 150)])  # crosses the 300 px border; its centre is in the second cell
    other = _stroke([(420, 150), (460, 150)])
    groups = split_cells([dot, crossing, other], 900, 3)
    assert [len(g) for g in groups] == [1, 2, 0]


def test_canvas_errors_are_readable(ctx, profile):
    service = GlyphCaptureService(ctx)
    with pytest.raises(DataImportError, match="pust"):
        service.save(profile.id, "a", _payload([]))
    with pytest.raises(DataImportError, match="linii pomocniczych"):
        service.save(profile.id, "a", {**_payload([_circle(150, 170, 20)]), "guides": None})
    with pytest.raises(DataImportError, match="jeden znak"):
        service.save(profile.id, "ab", _payload([_circle(150, 170, 20)]))


def test_edit_glyph_label_metrics_and_status(ctx, glyph_profile):
    glyph = ctx.repo.list_glyphs(glyph_profile.id, char="a")[0]
    service = GlyphCaptureService(ctx)
    edited = service.edit(glyph.id, char="o", baseline=glyph.baseline - 2, x_height=glyph.x_height * 1.1,
                          status="rejected")
    assert (edited.char, edited.status) == ("o", "rejected")
    assert edited.baseline == pytest.approx(glyph.baseline - 2)
    assert edited.x_height == pytest.approx(glyph.x_height * 1.1)
    with pytest.raises(DataImportError):
        service.edit(glyph.id, char="  ")
    with pytest.raises(DataImportError):
        service.edit(glyph.id, status="gone")


def test_glyph_needs_puts_missing_characters_first():
    needs = glyph_needs({"a": 1, "b": 3, "ą": 2}, ["lower"])
    chars = [n.char for n in needs]
    assert "b" not in chars  # enough variants
    assert chars.index("c") < chars.index("a") < chars.index("ą")  # missing, then 1/3, then 2/3
    assert all(n.target == 3 for n in needs)


def test_preview_text_contains_the_character():
    for char in "jąŻ7?":
        assert char in preview_text(char)
