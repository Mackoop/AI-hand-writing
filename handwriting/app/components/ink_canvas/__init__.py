"""Bidirectional, dependency-free ink canvas for Apple Pencil and touch."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit.components.v1 as components

_component = components.declare_component("handwriting_ink_canvas", path=str(Path(__file__).parent))


def ink_canvas(*, key: str, height: int = 330, line_count: int = 3, x_height: int = 24, cells: int = 0,
               save_label: str = "Zapisz i dalej →", hint: str = "Napisz tutaj…") -> dict[str, Any] | None:
    """Render the canvas and return a payload only when its Save button is used.

    Each of the ``line_count`` rows gets four guide lines (capitals, x-height, baseline,
    descenders) sized from ``x_height`` in CSS pixels; the saved image contains ink only.
    With ``cells`` > 1 the canvas is split into numbered vertical cells (one glyph variant
    each). The payload carries the strokes (CSS px), the guide rows (``guides``: ``cap``,
    ``xLine``, ``baseline``, ``descender``) and ``cells``, so the server can place ink
    exactly on the guides.
    """
    return _component(height=height, lineCount=line_count, xHeight=x_height, cells=cells, saveLabel=save_label,
                      hintText=hint, default=None, key=key)
