"""Note composer: document → tokens → handwriting → lines → pages.

The composer is backend-agnostic: words are produced by any
:class:`~handwriting.models.base.HandwritingModel`, formulas by a math
renderer. Layout decisions (line breaking, vertical placement, variation) are
deterministic for a given seed, so single lines or pages can be regenerated
without moving the rest of the document.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from typing import Protocol

import numpy as np
from PIL import Image

from handwriting.core.config import GenerationConfig
from handwriting.core.errors import GenerationError, HandwritingError
from handwriting.core.ink import InkImage
from handwriting.generation.document import Block, Document, parse_document
from handwriting.generation.footer import add_page_footer
from handwriting.generation.layout import (
    ComposedDocument,
    ComposedPage,
    LayoutLine,
    LineVariation,
    PageGeometry,
    PlacedToken,
    Token,
    drift_for,
)
from handwriting.generation.paper import composite_ink, render_paper, to_uint8
from handwriting.generation.strokes import draw_strokes, jitter_path
from handwriting.models.base import HandwritingModel
from handwriting.utils.images import hex_to_rgb
from handwriting.utils.seed import derive_seed, make_rng
from handwriting.utils.text import normalize_text

log = logging.getLogger(__name__)

ProgressFn = Callable[[float, str], None]
LINEBREAK = "\n"
HEADING_SCALE = {1: 1.45, 2: 1.25, 3: 1.1}
MATH_BLOCK_SCALE = 1.1


class MathRendererProtocol(Protocol):
    def render(self, latex: str, x_height: float, seed: int = 0, display: bool = False) -> InkImage: ...


class NoteComposer:
    """Turns note source text into composed, renderable pages."""

    def __init__(self, backend: HandwritingModel, config: GenerationConfig,
                 math_renderer: MathRendererProtocol | None = None, batch_size: int = 16) -> None:
        self.backend = backend
        self.config = config
        self.math = math_renderer
        self.batch_size = max(1, batch_size)

    # ------------------------------------------------------------------ public
    def compose(self, source: str, progress: ProgressFn | None = None) -> ComposedDocument:
        """Compose a note (see :mod:`handwriting.generation.document` for syntax)."""
        document = parse_document(normalize_text(source))
        if not document.blocks:
            raise GenerationError("Dokument jest pusty — wpisz tekst notatki.")
        geometry = PageGeometry.from_settings(self.config.page)
        block_tokens = self._tokenize(document)
        tokens = [t for _, toks in block_tokens for t in toks if isinstance(t, Token)]
        self._render_tokens(tokens, geometry, progress)
        pages = self._flow(block_tokens, geometry)
        composed = ComposedDocument(pages, self.config.page.model_copy(), self.config.variation.model_copy(),
                                    self.config.seed, self.backend.name)
        if progress:
            progress(1.0, "Gotowe")
        return composed

    def regenerate_line(self, doc: ComposedDocument, page_index: int, line_index: int) -> None:
        """Re-generate the handwriting of one line with new seeds (in place)."""
        line = self._line(doc, page_index, line_index)
        self._regenerate(doc, [line])

    def regenerate_page(self, doc: ComposedDocument, page_index: int) -> None:
        """Re-generate all lines of one page with new seeds (in place)."""
        if not 0 <= page_index < len(doc.pages):
            raise GenerationError(f"Strona {page_index + 1} nie istnieje.")
        self._regenerate(doc, doc.pages[page_index].lines)

    def render_page(self, doc: ComposedDocument, page_index: int) -> Image.Image:
        """Render one composed page to an RGB image."""
        return render_page(doc, page_index)

    # -------------------------------------------------------------- tokenizing
    def _tokenize(self, document: Document) -> list[tuple[Block, list[Token | str]]]:
        seed = self.config.seed
        out: list[tuple[Block, list[Token | str]]] = []
        for bi, block in enumerate(document.blocks):
            tokens: list[Token | str] = []
            counter = 0

            def tok(kind: str, text: str, scale: float = 1.0) -> Token:
                nonlocal counter
                counter += 1
                return Token(kind, text, derive_seed(seed, "tok", bi, counter, text), scale)

            if block.kind == "math_block":
                token = tok("math", block.latex, MATH_BLOCK_SCALE)
                token.display = True
                tokens.append(token)
            elif block.kind == "rule":
                tokens.append(tok("rule", "---"))
            elif block.kind in ("heading", "paragraph", "list_item"):
                scale = HEADING_SCALE.get(block.level, 1.0) if block.kind == "heading" else 1.0
                if block.kind == "list_item":
                    tokens.append(tok("marker", block.marker))
                glue_next = False  # the previous inline ended without a space
                for inline in block.inlines:
                    if inline.kind == "math":
                        token = tok("math", inline.value, scale)
                        token.glued = glue_next
                        tokens.append(token)
                        glue_next = True
                        continue
                    for li, segment in enumerate(inline.value.split("\n")):
                        if li > 0:
                            tokens.append(LINEBREAK)
                        for wi, word in enumerate(segment.split()):
                            token = tok("word", word, scale)
                            # "$g$, jeżeli", "$f$." — punctuation written right after a formula
                            token.glued = glue_next and li == 0 and wi == 0 and not segment[:1].isspace()
                            tokens.append(token)
                    glue_next = bool(inline.value) and not inline.value[-1].isspace()
            out.append((block, tokens))
        return out

    # --------------------------------------------------------------- rendering
    def _render_tokens(self, tokens: list[Token], geometry: PageGeometry, progress: ProgressFn | None) -> None:
        xh = geometry.x_height
        words = [t for t in tokens if t.kind == "word" or (t.kind == "marker" and t.text != "-")]
        total = max(1, len(tokens))
        done = 0
        by_scale: dict[float, list[Token]] = {}
        for token in words:
            by_scale.setdefault(token.scale, []).append(token)
        for scale, group in by_scale.items():
            for start in range(0, len(group), self.batch_size):
                chunk = group[start : start + self.batch_size]
                try:
                    inks = self.backend.generate_words([t.text for t in chunk], [t.seed for t in chunk], xh * scale)
                except HandwritingError:
                    raise
                except Exception as exc:  # backend failures must be readable
                    log.exception("Błąd generowania słów")
                    raise GenerationError(f"Backend {self.backend.display_name} zgłosił błąd: {exc}") from exc
                for token, ink in zip(chunk, inks):
                    token.ink = ink
                done += len(chunk)
                if progress:
                    progress(min(0.99, done / total), f"Generowanie słów: {done}/{len(words)}")
        for token in tokens:
            if token.kind == "math":
                token.ink = self._render_math(token, xh)
            elif token.kind == "marker" and token.text == "-":
                token.ink = dash_marker(xh * token.scale, np.random.default_rng(token.seed))
            elif token.kind == "rule":
                token.ink = hand_rule(geometry.text_width * 0.6, xh, np.random.default_rng(token.seed))
            done += 1 if token.kind in ("math", "rule") or token.text == "-" else 0
        if progress:
            progress(0.99, "Skład strony")

    def _render_math(self, token: Token, xh: float) -> InkImage:
        if self.math is None:
            token.warnings.append("Brak renderera matematyki — wzór wstawiono jako tekst.")
            return self._latex_as_text(token, xh)
        try:
            return self.math.render(token.text, xh * token.scale, token.seed, display=token.display)
        except HandwritingError as exc:
            token.warnings.append(f"Nie udało się złożyć wzoru „{token.text}”: {exc.message} — wstawiono tekst źródłowy.")
            return self._latex_as_text(token, xh)

    def _latex_as_text(self, token: Token, xh: float) -> InkImage:
        return self.backend.generate_line(token.text, token.seed, xh * token.scale)

    # --------------------------------------------------------------------- flow
    def _flow(self, block_tokens: list[tuple[Block, list[Token | str]]], geometry: PageGeometry) -> list[ComposedPage]:
        page_cfg = self.config.page
        state = _FlowState(geometry)
        word_gap = self.config.glyph.word_spacing * geometry.x_height
        for bi, (block, tokens) in enumerate(block_tokens):
            if block.kind == "page_break":
                state.new_page()
                continue
            if block.kind == "heading":
                if not state.page_empty:
                    state.slot += 0.9
                self._flow_tokens(state, bi, block, tokens, geometry.content_left, geometry.text_width,
                                  geometry.content_left, word_gap, kind="heading", underline=block.level == 1)
                state.slot += 0.25
            elif block.kind == "paragraph":
                self._flow_tokens(state, bi, block, tokens, geometry.content_left, geometry.text_width,
                                  geometry.content_left, word_gap, kind="text")
                state.slot += page_cfg.paragraph_spacing
            elif block.kind == "list_item":
                indent = block.level * page_cfg.list_indent_mm * geometry.px_per_mm
                marker = tokens[0] if tokens and isinstance(tokens[0], Token) else None
                x0 = geometry.content_left + indent
                hang = x0 + (marker.ink.width + 0.6 * word_gap if marker and marker.ink else 0)
                self._flow_tokens(state, bi, block, tokens, x0, geometry.content_right - x0, hang, word_gap,
                                  kind="text")
            elif block.kind in ("math_block", "rule"):
                token = tokens[0]
                assert isinstance(token, Token)
                self._place_centered(state, bi, block, token, geometry)
                state.slot += 0.3 if block.kind == "math_block" else 0.0
            if block.kind == "list_item":
                nxt = block_tokens[bi + 1][0].kind if bi + 1 < len(block_tokens) else None
                if nxt != "list_item":
                    state.slot += page_cfg.paragraph_spacing
        return state.pages

    def _flow_tokens(self, state: "_FlowState", bi: int, block: Block, tokens: list[Token | str], first_x: float,
                     first_width: float, rest_x: float, word_gap: float, kind: str, underline: bool = False) -> None:
        geometry = state.geometry
        line_no = 0
        current: list[Token] = []
        width = 0.0
        variation = self._variation(bi, line_no, geometry)
        x_start, max_w = first_x, first_width

        def flush() -> None:
            nonlocal current, width, line_no, variation, x_start, max_w
            if current:
                self._emit_line(state, bi, line_no, kind, current, x_start, max_w, word_gap, variation, underline)
                line_no += 1
            current, width = [], 0.0
            variation = self._variation(bi, line_no, geometry)
            x_start = rest_x
            max_w = first_width - (rest_x - first_x)

        for item in tokens:
            if item == LINEBREAK:
                flush()
                continue
            assert isinstance(item, Token)
            if item.ink is None:
                continue
            w = item.ink.width
            gap = word_gap * item.scale if current and not item.glued else 0.0
            limit = max_w - variation.ragged
            # a glued token ("," after a formula) does not start a new line while it fits
            if current and width + gap + w > limit and not (item.glued and width + w <= max_w):
                flush()
                gap = 0.0
            if not current and w > max_w:
                factor = max_w / w
                item.ink = item.ink.scaled(factor)
                item.warnings.append(f"Słowo „{item.text}” było szersze niż linia — zmniejszono je ({factor:.0%}).")
                w = item.ink.width
            current.append(item)
            width += gap + w
        flush()

    def _variation(self, bi: int, line_no: int, geometry: PageGeometry) -> LineVariation:
        return LineVariation(self.config.variation, geometry, make_rng(self.config.seed, "line", bi, line_no))

    def _emit_line(self, state: "_FlowState", bi: int, line_no: int, kind: str, tokens: list[Token], x_start: float,
                   max_w: float, word_gap: float, variation: LineVariation, underline: bool) -> None:
        placed: list[PlacedToken] = []
        x = x_start
        for i, token in enumerate(tokens):
            assert token.ink is not None
            last = i == len(tokens) - 1
            gap = variation.word_gap(word_gap * token.scale) if not last and not tokens[i + 1].glued else 0.0
            if token.kind == "marker":
                gap = 0.6 * word_gap
            placed.append(PlacedToken(token, x, 0.0, gap))
            x += token.ink.width + gap
        ascent = max(t.token.ink.ascent for t in placed if t.token.ink)
        descent = max(t.token.ink.descent for t in placed if t.token.ink)
        line = LayoutLine(
            id=f"b{bi}l{line_no}", block_index=bi, kind=kind, tokens=placed, x_start=x_start, max_width=max_w,
            baseline_y=0.0, angle_deg=variation.angle, drift_phase=variation.phase, underline=underline,
        )
        state.place(line, ascent, descent)
        _apply_drift(line, self.config.variation, state.geometry)

    def _place_centered(self, state: "_FlowState", bi: int, block: Block, token: Token, geometry: PageGeometry) -> None:
        if token.ink is None:
            return
        ink = token.ink
        if ink.width > geometry.text_width:
            token.ink = ink = ink.scaled(geometry.text_width / ink.width)
            token.warnings.append("Wzór był szerszy niż strona — zmniejszono go.")
        variation = self._variation(bi, 0, geometry)
        x = geometry.content_left + (geometry.text_width - ink.width) / 2
        line = LayoutLine(
            id=f"b{bi}l0", block_index=bi, kind="math_block" if block.kind == "math_block" else "rule",
            tokens=[PlacedToken(token, x, 0.0, 0.0)], x_start=x, max_width=ink.width, baseline_y=0.0,
            align="center", angle_deg=variation.angle * 0.5, drift_phase=variation.phase,
        )
        state.place(line, ink.ascent, ink.descent)
        _apply_drift(line, self.config.variation, geometry)

    # ------------------------------------------------------------ regeneration
    @staticmethod
    def _line(doc: ComposedDocument, page_index: int, line_index: int) -> LayoutLine:
        if not 0 <= page_index < len(doc.pages):
            raise GenerationError(f"Strona {page_index + 1} nie istnieje.")
        lines = doc.pages[page_index].lines
        if not 0 <= line_index < len(lines):
            raise GenerationError(f"Linia {line_index + 1} nie istnieje na stronie {page_index + 1}.")
        return lines[line_index]

    def _regenerate(self, doc: ComposedDocument, lines: list[LayoutLine]) -> None:
        geometry = doc.geometry
        tokens: list[Token] = []
        for line in lines:
            line.regen += 1
            for placed in line.tokens:
                token = placed.token
                token.seed = derive_seed(token.seed, "regen", line.regen)
                token.warnings = []
                if token.kind in ("word", "math") or (token.kind == "marker" and token.text != "-"):
                    token.ink = None
                    tokens.append(token)
        self._render_tokens(tokens, geometry, None)
        for line in lines:
            _relayout_line(line, doc, geometry)


class _FlowState:
    """Vertical cursor over pages/line slots."""

    def __init__(self, geometry: PageGeometry) -> None:
        self.geometry = geometry
        self.pages: list[ComposedPage] = [ComposedPage(0)]
        self.slot = 0.0

    @property
    def page_empty(self) -> bool:
        return not self.pages[-1].lines

    def new_page(self) -> None:
        if self.page_empty and len(self.pages) > 0 and self.slot == 0.0:
            return
        self.pages.append(ComposedPage(len(self.pages)))
        self.slot = 0.0

    def place(self, line: LayoutLine, ascent: float, descent: float) -> None:
        g = self.geometry
        extra_above = max(0.0, (ascent - 0.72 * g.line_pitch) / g.line_pitch)
        extra_below = max(0.0, (descent - 0.38 * g.line_pitch) / g.line_pitch)
        slot = g.normalize_slot(self.slot + extra_above)
        if not g.fits(slot, descent) and not self.page_empty:
            self.pages.append(ComposedPage(len(self.pages)))
            slot = g.normalize_slot(extra_above)
        line.baseline_y = g.baseline_at(slot)
        self.pages[-1].lines.append(line)
        self.slot = slot + 1.0 + extra_below


def _apply_drift(line: LayoutLine, variation, geometry: PageGeometry) -> None:
    for placed in line.tokens:
        if placed.token.ink is None:
            continue
        center = placed.x - line.x_start + placed.token.ink.width / 2
        placed.dy = drift_for(line, variation, geometry, center)


def _relayout_line(line: LayoutLine, doc: ComposedDocument, geometry: PageGeometry) -> None:
    total = sum(p.token.ink.width + p.gap_after for p in line.tokens if p.token.ink)
    if line.align == "center":
        line.x_start = geometry.content_left + (geometry.text_width - total) / 2
        line.max_width = total
    elif total > line.max_width * 1.02 and total > 0:
        factor = max(0.8, line.max_width / total)
        for placed in line.tokens:
            if placed.token.ink is not None:
                placed.token.ink = placed.token.ink.scaled(factor)
            placed.gap_after *= factor
    x = line.x_start
    for placed in line.tokens:
        placed.x = x
        if placed.token.ink is not None:
            x += placed.token.ink.width + placed.gap_after
    _apply_drift(line, doc.variation, geometry)


# ------------------------------------------------------------------ drawing


def dash_marker(x_height: float, rng: np.random.Generator) -> InkImage:
    """Hand-drawn dash used as a bullet."""
    length = 0.9 * x_height
    pad = 0.3 * x_height
    h = int(math.ceil(x_height * 1.2 + 2 * pad))
    w = int(math.ceil(length + 2 * pad))
    canvas = np.zeros((h, w), np.uint8)
    y = pad + 0.55 * x_height
    path = jitter_path([(pad, y + 0.03 * x_height), (pad + length / 2, y), (pad + length, y - 0.04 * x_height)],
                       0.03 * x_height, rng)
    draw_strokes(canvas, [path], max(1.2, 0.11 * x_height), rng)
    return InkImage(canvas, pad + x_height, x_height, meta={"procedural": "dash"}).trimmed(pad=1, horizontal_only=True)


def hand_rule(length: float, x_height: float, rng: np.random.Generator) -> InkImage:
    """Hand-drawn horizontal rule."""
    pad = 0.4 * x_height
    n = max(8, int(length / (2 * x_height)))
    xs = np.linspace(pad, pad + length, n)
    ys = pad + 0.2 * x_height + np.cumsum(rng.normal(0, 0.02 * x_height, n))
    canvas = np.zeros((int(pad * 2 + x_height), int(length + 2 * pad) + 1), np.uint8)
    draw_strokes(canvas, [list(zip(xs.tolist(), ys.tolist()))], max(1.2, 0.1 * x_height), rng)
    return InkImage(canvas, pad + 0.5 * x_height, x_height, meta={"procedural": "rule"})


def render_page(doc: ComposedDocument, page_index: int) -> Image.Image:
    """Render a composed page (paper + ink) to an RGB :class:`PIL.Image`."""
    if not 0 <= page_index < len(doc.pages):
        raise GenerationError(f"Strona {page_index + 1} nie istnieje.")
    settings = doc.page_settings
    geometry = doc.geometry
    page = render_paper(settings, geometry, seed=derive_seed(doc.seed, "paper", page_index))
    ink_rgb = hex_to_rgb(settings.ink_color)
    for line in doc.pages[page_index].lines:
        right = line.x_start
        for placed in line.tokens:
            ink = placed.token.ink
            if ink is None:
                continue
            top = int(round(line.baseline_y + placed.dy - ink.baseline))
            composite_ink(page, ink.alpha, int(round(placed.x)), top, ink_rgb)
            right = max(right, placed.x + ink.width)
        if line.underline and line.tokens:
            _draw_underline(page, line, right, geometry, ink_rgb, doc.seed)
    image = Image.fromarray(to_uint8(page), "RGB")
    if settings.star_footer:
        add_page_footer(image, settings.dpi, settings.margin_bottom_mm)
    return image


def _draw_underline(page: np.ndarray, line: LayoutLine, right: float, geometry: PageGeometry,
                    ink_rgb: tuple[int, int, int], seed: int) -> None:
    rng = make_rng(seed, "underline", line.id, line.regen)
    xh = geometry.x_height
    y0 = line.baseline_y + 0.45 * xh
    length = right - line.x_start
    xs = np.linspace(0, length, max(6, int(length / (2 * xh))))
    ys = [y0 + line.tokens[0].dy + math.tan(math.radians(line.angle_deg)) * x + rng.normal(0, 0.03 * xh) for x in xs]
    pad = int(xh)
    canvas = np.zeros((int(2 * pad + 2 * xh), int(length + 2 * pad)), np.uint8)
    top = int(min(ys)) - pad
    pts = [(float(x + pad), float(y - top)) for x, y in zip(xs, ys)]
    draw_strokes(canvas, [pts], max(1.2, 0.09 * xh), rng)
    composite_ink(page, canvas, int(line.x_start) - pad, top, ink_rgb)
