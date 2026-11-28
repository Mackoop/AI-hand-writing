"""Star requests (texts, page footer, worksheet line) and the minimal PDF writer."""

from __future__ import annotations

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image

from handwriting.core.config import GenerationConfig
from handwriting.core.errors import ExportError
from handwriting.export.pdf import pdf_bytes
from handwriting.generation.footer import add_page_footer
from handwriting.project import FOOTER_TEXT, REPO_SHORT, REPO_URL, STAR_STEPS, star_message


def test_star_message_gives_browser_steps_not_commands():
    message = star_message()
    assert REPO_URL in message and "Star" in message
    assert all(step in message for step in STAR_STEPS)
    for command in ("gh ", "curl", "api.github.com", "PUT "):
        assert command not in message  # starring happens in the browser, never through commands
    assert REPO_SHORT in FOOTER_TEXT


def test_footer_is_on_by_default():
    assert GenerationConfig().page.star_footer is True


def test_page_footer_stays_in_the_bottom_margin():
    dpi, margin_mm = 100, 18.0
    page = Image.new("RGB", (827, 1169), "white")
    add_page_footer(page, dpi, margin_mm)
    ink = np.asarray(page.convert("L")) < 250
    rows = np.where(ink.any(axis=1))[0]
    assert rows.size > 0
    margin_px = margin_mm / 25.4 * dpi
    assert rows.min() > page.height - margin_px  # never over the note text
    assert rows.max() < page.height - 1


def _render_pdf_page(data: bytes, index: int, dpi: int) -> np.ndarray:
    doc = pdfium.PdfDocument(data)
    return np.asarray(doc[index].render(scale=dpi / 72, grayscale=True).to_pil().convert("L"))


def test_pdf_writer_roundtrip_gray_and_rgb():
    gray = Image.new("L", (400, 300), 255)
    gray.paste(0, (100, 100, 200, 200))
    rgb = Image.new("RGB", (400, 300), (250, 250, 240))
    data = pdf_bytes([gray, rgb], 100, title="Zażółć gęślą jaźń")
    doc = pdfium.PdfDocument(data)
    assert len(doc) == 2
    assert doc.get_metadata_dict()["Title"] == "Zażółć gęślą jaźń"
    width, height = doc[0].get_size()
    assert abs(width - 400 / 100 * 72) < 0.01 and abs(height - 300 / 100 * 72) < 0.01
    page = _render_pdf_page(data, 0, 100)
    assert page[150, 150] < 10 and page[50, 50] > 245  # pixels survive unchanged (lossless)
    assert pdf_bytes([rgb], 100, lossless=False)[:4] == b"%PDF"


def test_pdf_writer_rejects_bad_input():
    with pytest.raises(ExportError):
        pdf_bytes([], 200)
    with pytest.raises(ExportError):
        pdf_bytes([Image.new("L", (10, 10), 255)], 10)


def test_worksheet_has_star_line_above_page_code(ctx):
    from handwriting.data.template_sheet import CONTENT_BOTTOM, SheetOptions, create_sheet

    _, data = create_sheet(ctx.db, SheetOptions(max_pages=1), None, "", None)
    dpi = 150
    page = _render_pdf_page(data, 0, dpi)
    mm = lambda value: round(value / 25.4 * dpi)  # noqa: E731
    star_band = page[mm(CONTENT_BOTTOM + 4.0):mm(CONTENT_BOTTOM + 5.2), mm(30):mm(180)]
    gap = page[mm(CONTENT_BOTTOM + 6.2):mm(CONTENT_BOTTOM + 7.2), mm(30):mm(180)]
    assert (star_band < 200).sum() > 50  # the request line is printed
    assert (gap < 200).sum() == 0  # and does not touch the page code cells below
