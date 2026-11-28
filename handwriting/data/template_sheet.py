"""Handwriting worksheet (PDF) for collecting missing samples.

The sheet contains character cells (alphabet with Polish letters, digits,
punctuation, math symbols, Greek letters), lines for short words, sentences
and example equations. Four black corner markers and a binary page code make
it possible to read a scanned, filled sheet automatically
(:mod:`handwriting.data.sheet_reader`): every cell's character and every
line's text are known from the layout, so no manual transcription is needed.

All coordinates are in millimetres on an A4 page.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from handwriting.core.charset import (
    BRACKETS,
    DIGITS,
    GREEK_LOWER,
    GREEK_UPPER,
    MATH_SYMBOLS,
    POLISH_LOWER,
    POLISH_UPPER,
    PUNCTUATION,
)
from handwriting.core.database import Database, utcnow
from handwriting.core.errors import ExportError
from handwriting.generation.footer import draw_footer, footer_font

PAGE_W, PAGE_H = 210.0, 297.0
MARKER_SIZE = 8.0
MARKER_MARGIN = 10.0
MARKER_CENTERS = [
    (MARKER_MARGIN + MARKER_SIZE / 2, MARKER_MARGIN + MARKER_SIZE / 2),
    (PAGE_W - MARKER_MARGIN - MARKER_SIZE / 2, MARKER_MARGIN + MARKER_SIZE / 2),
    (PAGE_W - MARKER_MARGIN - MARKER_SIZE / 2, PAGE_H - MARKER_MARGIN - MARKER_SIZE / 2),
    (MARKER_MARGIN + MARKER_SIZE / 2, PAGE_H - MARKER_MARGIN - MARKER_SIZE / 2),
]  # TL, TR, BR, BL
CODE_BITS = 20
CODE_CELL = 3.5
CODE_GAP = 1.0
CODE_Y = PAGE_H - MARKER_MARGIN - MARKER_SIZE / 2 - CODE_CELL / 2
CODE_X0 = (PAGE_W - (CODE_BITS * CODE_CELL + (CODE_BITS - 1) * CODE_GAP)) / 2

CONTENT_LEFT, CONTENT_RIGHT = 15.0, 195.0
CONTENT_TOP, CONTENT_BOTTOM = 30.0, 272.0

CELL_W, CELL_BOX_H, CELL_LABEL_H, CELL_GAP_X, CELL_GAP_Y = 13.0, 13.0, 4.0, 2.0, 2.5
CELL_XHEIGHT_FROM_TOP = 5.5
CELL_BASELINE_FROM_TOP = 9.5
LINE_BOX_H, LINE_LABEL_H, LINE_GAP = 13.0, 5.0, 3.0
LINE_BASELINE_FROM_TOP = 9.0
MATH_BOX_H = 22.0
MATH_LABEL_H = 15.0
MATH_BASELINE_FROM_TOP = 13.0

GUIDE_GRAY = 0.80
BOX_GRAY = 0.62

DEFAULT_WORDS = [
    "zażółć", "gęślą", "jaźń", "źdźbło", "łódź", "chrząszcz", "pięść", "ćma", "żółw", "mąka",
    "Łódź", "Świnoujście", "Źródło", "Ćwiczenie", "Ósemka", "Żaba", "Ąę", "notatki", "wykład", "funkcja",
]
DEFAULT_SENTENCES = [
    "Pchnąć w tę łódź jeża lub ośm skrzyń fig.",
    "Mężny bądź, chroń pułk twój i sześć flag.",
    "Stróż pchał kość w quiz gędźb vel fax myjń.",
    "Dość gróźb fuzją, klnę, pych i małżeństw!",
    "Wynik: 12,5 ± 0,3 (około 13%) - patrz str. 4.",
    "Czy granica istnieje? Tak; wynosi 1/2.",
]
DEFAULT_EQUATIONS = [
    (r"\frac{x+1}{2}", "(x+1)/2 — ułamek"),
    (r"\int_0^1 x^2\,dx", "całka od 0 do 1 z x² dx"),
    (r"\sum_{n=1}^{\infty}\frac{1}{n^2}", "suma od n=1 do ∞ z 1/n²"),
    (r"\sqrt{x^2+y^2}", "pierwiastek z x²+y²"),
    (r"a^2 + b^2 = c^2", "a² + b² = c²"),
    (r"\alpha + \beta = \gamma", "α + β = γ"),
    (r"\lim_{x \to 0} \frac{\sin x}{x} = 1", "lim x→0 z sin x / x = 1"),
    (r"f(x) = 3x - 2", "f(x) = 3x − 2"),
]


@dataclass
class SheetOptions:
    """What to put on the worksheet."""

    variants_lower: int = 3
    variants_upper: int = 2
    variants_digits: int = 3
    variants_other: int = 2
    include_greek: bool = True
    include_math: bool = True
    words: list[str] = field(default_factory=lambda: list(DEFAULT_WORDS))
    sentences: list[str] = field(default_factory=lambda: list(DEFAULT_SENTENCES))
    equations: list[tuple[str, str]] = field(default_factory=lambda: list(DEFAULT_EQUATIONS))
    only_chars: str | None = None  # restrict cells to these characters (missing ones)
    existing_counts: dict[str, int] = field(default_factory=dict)
    title: str = "Arkusz pisma"
    max_pages: int | None = None  # keep only the first N pages (glyph cells come first)


def glyph_requests(options: SheetOptions) -> list[str]:
    """Characters (with repetitions) that get a cell on the sheet."""
    groups: list[tuple[str, int]] = [
        (POLISH_LOWER + "qvx", options.variants_lower),
        (POLISH_UPPER + "QVX", options.variants_upper),
        (DIGITS, options.variants_digits),
        (PUNCTUATION + BRACKETS, options.variants_other),
    ]
    if options.include_math:
        groups.append((MATH_SYMBOLS, options.variants_other))
    if options.include_greek:
        groups.append((GREEK_LOWER + GREEK_UPPER, options.variants_other))
    cells: list[str] = []
    for chars, count in groups:
        for ch in dict.fromkeys(chars):
            if options.only_chars is not None and ch not in options.only_chars:
                continue
            missing = max(0, count - options.existing_counts.get(ch, 0)) if options.existing_counts else count
            cells.extend([ch] * missing)
    return cells


def build_layout(options: SheetOptions, sheet_id: int = 0) -> dict[str, Any]:
    """Compute the positions of all cells and lines (pure function)."""
    pages: list[dict[str, Any]] = []
    page: dict[str, Any] = {"index": 0, "cells": [], "lines": []}
    y = CONTENT_TOP

    def new_page() -> None:
        nonlocal page, y
        pages.append(page)
        page = {"index": len(pages), "cells": [], "lines": []}
        y = CONTENT_TOP

    per_row = int((CONTENT_RIGHT - CONTENT_LEFT + CELL_GAP_X) // (CELL_W + CELL_GAP_X))
    cells = glyph_requests(options)
    row_h = CELL_LABEL_H + CELL_BOX_H + CELL_GAP_Y
    for start in range(0, len(cells), per_row):
        if y + row_h > CONTENT_BOTTOM:
            new_page()
        for col, ch in enumerate(cells[start : start + per_row]):
            x = CONTENT_LEFT + col * (CELL_W + CELL_GAP_X)
            top = y + CELL_LABEL_H
            page["cells"].append({
                "char": ch, "label": [x, y, CELL_W, CELL_LABEL_H], "box": [x, top, CELL_W, CELL_BOX_H],
                "baseline": top + CELL_BASELINE_FROM_TOP, "xheight": top + CELL_XHEIGHT_FROM_TOP,
            })
        y += row_h

    def add_lines(texts: list[tuple[str, str, str]], box_h: float, baseline_from_top: float,
                  label_h: float = LINE_LABEL_H) -> None:
        nonlocal y
        for kind, transcription, label in texts:
            if y + label_h + box_h > CONTENT_BOTTOM:
                new_page()
            top = y + label_h
            page["lines"].append({
                "type": kind, "text": transcription, "label_text": label,
                "label": [CONTENT_LEFT, y, CONTENT_RIGHT - CONTENT_LEFT, label_h],
                "box": [CONTENT_LEFT, top, CONTENT_RIGHT - CONTENT_LEFT, box_h],
                "baseline": top + baseline_from_top,
            })
            y = top + box_h + LINE_GAP

    if options.words:
        chunks = [options.words[i : i + 4] for i in range(0, len(options.words), 4)]
        add_lines([("text", " ".join(c), " ".join(c)) for c in chunks], LINE_BOX_H, LINE_BASELINE_FROM_TOP)
    add_lines([("text", s, s) for s in options.sentences], LINE_BOX_H, LINE_BASELINE_FROM_TOP)
    if options.include_math:
        add_lines([("math", latex, desc) for latex, desc in options.equations],
                  MATH_BOX_H, MATH_BASELINE_FROM_TOP, MATH_LABEL_H)
        for page_item in pages + [page]:
            for line in page_item["lines"]:
                if line["type"] == "math":
                    line["reference_latex"] = line["text"]
    if page["cells"] or page["lines"] or not pages:
        pages.append(page)
    if options.max_pages:
        pages = pages[: options.max_pages]
    return {"version": 2, "sheet_id": sheet_id, "title": options.title, "page_mm": [PAGE_W, PAGE_H],
            "markers": MARKER_CENTERS, "pages": pages}


def encode_page_code(sheet_id: int, page_index: int) -> list[int]:
    """20-bit code: 12 bits sheet id, 5 bits page index, 3 bits checksum."""
    if not 0 <= sheet_id < 4096 or not 0 <= page_index < 32:
        raise ValueError("sheet_id < 4096 i page_index < 32")
    bits = [(sheet_id >> i) & 1 for i in range(11, -1, -1)] + [(page_index >> i) & 1 for i in range(4, -1, -1)]
    checksum = sum(bits) % 8
    return bits + [(checksum >> i) & 1 for i in range(2, -1, -1)]


def decode_page_code(bits: list[int]) -> tuple[int, int] | None:
    """Inverse of :func:`encode_page_code`; ``None`` when the checksum fails."""
    if len(bits) != CODE_BITS:
        return None
    data, check = bits[:17], bits[17:]
    if sum(data) % 8 != int("".join(map(str, check)), 2):
        return None
    return int("".join(map(str, data[:12])), 2), int("".join(map(str, data[12:17])), 2)


def code_cells() -> list[tuple[float, float, float, float]]:
    return [(CODE_X0 + i * (CODE_CELL + CODE_GAP), CODE_Y - CODE_CELL / 2, CODE_CELL, CODE_CELL) for i in range(CODE_BITS)]


# ------------------------------------------------------------------ rendering

SHEET_DPI = 300  # the worksheet is drawn as a 300-dpi page (print at 100 %)


class _Canvas:
    """One A4 worksheet page drawn with Pillow; coordinates in millimetres."""

    def __init__(self, dpi: int = SHEET_DPI) -> None:
        self.dpi = dpi
        self.image = Image.new("L", (round(self.px(PAGE_W)), round(self.px(PAGE_H))), 255)
        self.draw = ImageDraw.Draw(self.image)

    def px(self, mm: float) -> float:
        return mm / 25.4 * self.dpi

    def _width(self, points: float) -> int:
        return max(1, round(points / 72.0 * self.dpi))

    def rect(self, x: float, y: float, w: float, h: float, gray: float | None = None, fill: float | None = None,
             width: float = 0.4) -> None:
        box = [self.px(x), self.px(y), self.px(x + w), self.px(y + h)]
        self.draw.rectangle(box, fill=None if fill is None else round(fill * 255),
                            outline=None if gray is None else round(gray * 255),
                            width=self._width(width) if gray is not None else 0)

    def hline(self, x0: float, x1: float, y: float, gray: float, width: float, dashed: bool = False) -> None:
        color, lw, py = round(gray * 255), self._width(width), self.px(y)
        if not dashed:
            self.draw.line([(self.px(x0), py), (self.px(x1), py)], fill=color, width=lw)
            return
        on, off = self.px(1 * 25.4 / 72), self.px(2 * 25.4 / 72)  # dash pattern [1 2] in points
        x, end = self.px(x0), self.px(x1)
        while x < end:
            self.draw.line([(x, py), (min(x + on, end), py)], fill=color, width=lw)
            x += on + off

    def text(self, x: float, y: float, w: float, h: float, text: str, size: float = 9.0, gray: float = 0.0,
             align: str = "left") -> None:
        """Word-wrapped text inside a box (lines that do not fit are dropped)."""
        font = footer_font(max(6, round(size / 72.0 * self.dpi)))
        line_h = self.px(size * 1.25 * 25.4 / 72)
        lines: list[str] = []
        for paragraph in text.split("\n"):
            current = ""
            for word in paragraph.split(" "):
                trial = f"{current} {word}".strip()
                if current and self.draw.textlength(trial, font=font) > self.px(w):
                    lines.append(current)
                    current = word
                else:
                    current = trial
            lines.append(current)
        top = self.px(y)
        for i, line in enumerate(lines):
            if (i + 1) * line_h > self.px(h) + 1 and i > 0:
                break
            width = self.draw.textlength(line, font=font)
            left = self.px(x) + {"left": 0.0, "center": (self.px(w) - width) / 2,
                                 "right": self.px(w) - width}.get(align, 0.0)
            self.draw.text((left, top + i * line_h), line, font=font, fill=round(gray * 255))

    def picture(self, png: bytes, x: float, y: float, w: float, h: float) -> None:
        """Paste an image scaled to fit the box (aspect ratio kept, centred)."""
        with Image.open(io.BytesIO(png)) as src:
            rgba = src.convert("RGBA")
        flat = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("L")
        scale = min(self.px(w) / flat.width, self.px(h) / flat.height)
        size = (max(1, round(flat.width * scale)), max(1, round(flat.height * scale)))
        flat = flat.resize(size, Image.Resampling.LANCZOS)
        left = round(self.px(x) + (self.px(w) - size[0]) / 2)
        top = round(self.px(y) + (self.px(h) - size[1]) / 2)
        self.image.paste(flat, (left, top))


def render_sheet_pdf(layout: dict[str, Any], path: str | Path | None = None, profile_name: str = "") -> bytes:
    """Draw the worksheet as PDF (returns bytes; also writes ``path`` if given)."""
    from handwriting.export.pdf import pdf_bytes

    total = len(layout["pages"])
    try:
        pages = []
        for page_layout in layout["pages"]:
            canvas = _Canvas()
            _draw_frame(canvas, layout, page_layout["index"], total, profile_name)
            for cell in page_layout["cells"]:
                _draw_cell(canvas, cell)
            for line in page_layout["lines"]:
                _draw_line(canvas, line)
            pages.append(canvas.image)
        data = pdf_bytes(pages, SHEET_DPI, title=layout.get("title", "Arkusz pisma"))
    except Exception as exc:
        raise ExportError(f"Nie udało się utworzyć arkusza PDF: {exc}") from exc
    if path is not None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(data)
    return data


@lru_cache(maxsize=64)
def _math_reference_png(latex: str) -> bytes:
    """Render a clean, typeset formula with Matplotlib's built-in MathText."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.mathtext import math_to_image

    output = io.BytesIO()
    math_to_image(
        f"${latex}$", output, prop=FontProperties(size=18), dpi=220,
        format="png", color="#172b3a",
    )
    return output.getvalue()


def _draw_frame(canvas: _Canvas, layout: dict[str, Any], index: int, total: int, profile_name: str) -> None:
    for cx, cy in MARKER_CENTERS:
        canvas.rect(cx - MARKER_SIZE / 2, cy - MARKER_SIZE / 2, MARKER_SIZE, MARKER_SIZE, fill=0.0)
    for bit, (x, y, w, h) in zip(encode_page_code(layout["sheet_id"], index), code_cells()):
        if bit:
            canvas.rect(x, y, w, h, fill=0.0)
        else:
            canvas.rect(x, y, w, h, gray=GUIDE_GRAY, width=0.3)
    header = f"{layout.get('title', 'Arkusz pisma')} — strona {index + 1}/{total}"
    if profile_name:
        header += f" — profil: {profile_name}"
    canvas.text(21, 11, 168, 6, header, size=10)
    canvas.text(21, 17, 168, 10,
                "Pisz ciemnym długopisem, każdy znak w osobnej ramce, stojąc na linii bazowej (ciągła linia). "
                "Kropkowana linia to wysokość małej litery. Nie zaginaj kartki i nie zasłaniaj czarnych kwadratów.",
                size=7, gray=0.25)
    canvas.text(21, CONTENT_BOTTOM + 0.6, 168, 3.5,
                f"Arkusz nr {layout['sheet_id']} — skanuj w 300 dpi (min. 200 dpi) albo zrób zdjęcie z góry, "
                "tak żeby były widoczne 4 czarne kwadraty.", size=6.5, gray=0.35, align="center")
    # request for a GitHub star, kept well above the page-code row
    draw_footer(canvas.image, canvas.dpi, canvas.px(CONTENT_BOTTOM + 4.6), color=round(0.45 * 255))


def _draw_guides(canvas: _Canvas, x: float, w: float, baseline: float, xheight: float | None) -> None:
    canvas.hline(x + 0.8, x + w - 0.8, baseline, GUIDE_GRAY, 0.6)
    if xheight is not None:
        canvas.hline(x + 0.8, x + w - 0.8, xheight, GUIDE_GRAY, 0.4, dashed=True)


def _draw_cell(canvas: _Canvas, cell: dict[str, Any]) -> None:
    x, y, w, h = cell["box"]
    canvas.rect(x, y, w, h, gray=BOX_GRAY, width=0.4)
    _draw_guides(canvas, x, w, cell["baseline"], cell["xheight"])
    lx, ly, lw, lh = cell["label"]
    canvas.text(lx, ly - 0.3, lw, lh + 1.2, cell["char"], size=8, gray=0.3, align="center")


def _draw_line(canvas: _Canvas, line: dict[str, Any]) -> None:
    x, y, w, h = line["box"]
    canvas.rect(x, y, w, h, gray=BOX_GRAY, width=0.4)
    _draw_guides(canvas, x, w, line["baseline"], None)
    lx, ly, lw, lh = line["label"]
    if line["type"] == "math" and lh >= 10.0:
        latex = line.get("reference_latex", line["text"])
        formula_w = lw * 0.72
        canvas.picture(_math_reference_png(latex), lx + 1.0, ly + 0.7, formula_w - 2.0, lh - 1.4)
        info_x = lx + formula_w + 1.0
        info_w = lw - formula_w - 1.0
        canvas.text(info_x, ly + 1.0, info_w, 3.5, "LaTeX", size=6.2, gray=0.25)
        canvas.text(info_x, ly + 4.3, info_w, lh - 4.8, latex, size=5.5, gray=0.45)
    elif line["type"] == "math":
        canvas.text(lx, ly - 0.2, lw, lh + 1, "Wzór: " + line["label_text"], size=8, gray=0.3)
    else:
        canvas.text(lx, ly - 0.2, lw, lh + 1, "Przepisz: " + line["label_text"], size=8, gray=0.3)


# ------------------------------------------------------------------- storage


def register_layout(db: Database, layout_without_id: dict[str, Any], profile_id: str | None) -> dict[str, Any]:
    """Store a layout in SQLite and return it with the assigned ``sheet_id``."""
    with db.connect() as conn:
        cur = conn.execute("INSERT INTO sheet_layouts (profile_id, layout_json, created_at) VALUES (?, ?, ?)",
                           (profile_id, "{}", utcnow()))
        sheet_id = int(cur.lastrowid) % 4096
        layout = dict(layout_without_id, sheet_id=sheet_id)
        conn.execute("UPDATE sheet_layouts SET layout_json = ? WHERE id = ?",
                     (json.dumps(layout, ensure_ascii=False), cur.lastrowid))
    return layout


def load_layout(db: Database, sheet_id: int) -> dict[str, Any] | None:
    rows = db.query("SELECT layout_json FROM sheet_layouts WHERE id % 4096 = ? ORDER BY id DESC", (sheet_id,))
    return json.loads(rows[0]["layout_json"]) if rows else None


def create_sheet(db: Database, options: SheetOptions, profile_id: str | None = None, profile_name: str = "",
                 path: str | Path | None = None) -> tuple[dict[str, Any], bytes]:
    """Build, register and render a worksheet. Returns ``(layout, pdf_bytes)``."""
    layout = register_layout(db, build_layout(options), profile_id)
    return layout, render_sheet_pdf(layout, path, profile_name)
