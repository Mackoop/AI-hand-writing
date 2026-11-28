"""Note document format (a small Markdown subset) and its parser.

Supported syntax::

    # Nagłówek 1 / ## Nagłówek 2 / ### Nagłówek 3
    Akapit — kolejne linie akapitu są łączone spacją,
    linia zakończona znakiem \\ wymusza złamanie wiersza.

    - punkt listy          (także "* " i "+ ")
      - podpunkt           (wcięcie ≥ 2 spacje)
    1. lista numerowana

    Wzór w tekście: $a^2 + b^2 = c^2$ (znak dolara: \\$)

    $$
    \\int_0^1 x^2\\,dx
    $$

    ---              (odręczna linia pozioma)
    \\newpage         (ręczny podział strony; także <!-- pagebreak -->)

Anything else is treated as paragraph text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_HEADING = re.compile(r"^(#{1,3})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)([-*+])\s+(.*)$")
_NUMBERED = re.compile(r"^(\s*)(\d{1,3})[.)]\s+(.*)$")
_PAGEBREAK = re.compile(r"^\s*(\\newpage|<!--\s*pagebreak\s*-->)\s*$", re.IGNORECASE)
_RULE = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")


@dataclass
class Inline:
    """A run of inline content: plain text or inline math (LaTeX)."""

    kind: str  # "text" | "math"
    value: str


@dataclass
class Block:
    """A block-level element of a note."""

    kind: str  # heading | paragraph | list_item | math_block | page_break | rule
    inlines: list[Inline] = field(default_factory=list)
    level: int = 0  # heading level (1-3) or list nesting level (0..)
    marker: str = ""  # list marker: "-" or "3."
    latex: str = ""  # math_block content
    hard_breaks: bool = False  # paragraph contains forced line breaks (split by "\n" text)

    def plain_text(self) -> str:
        return "".join(i.value if i.kind == "text" else f"${i.value}$" for i in self.inlines)


@dataclass
class Document:
    blocks: list[Block] = field(default_factory=list)

    def text_content(self) -> str:
        """All text (without math) — used for coverage/missing glyph checks."""
        parts = []
        for block in self.blocks:
            for inline in block.inlines:
                if inline.kind == "text":
                    parts.append(inline.value)
        return " ".join(parts)

    def math_expressions(self) -> list[str]:
        out = []
        for block in self.blocks:
            if block.kind == "math_block":
                out.append(block.latex)
            out.extend(i.value for i in block.inlines if i.kind == "math")
        return out


def parse_inlines(text: str) -> list[Inline]:
    """Split text into text and ``$...$`` math runs (``\\$`` = literal dollar)."""
    inlines: list[Inline] = []
    buf: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n and text[i + 1] == "$":
            buf.append("$")
            i += 2
            continue
        if ch == "$":
            end = i + 1
            while end < n and not (text[end] == "$" and text[end - 1] != "\\"):
                end += 1
            if end < n:  # closed math
                if buf:
                    inlines.append(Inline("text", "".join(buf)))
                    buf = []
                latex = text[i + 1 : end].strip()
                if latex:
                    inlines.append(Inline("math", latex))
                i = end + 1
                continue
        buf.append(ch)
        i += 1
    if buf:
        inlines.append(Inline("text", "".join(buf)))
    return inlines


def parse_document(source: str) -> Document:
    """Parse note source into a :class:`Document`."""
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[Block] = []
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        if not paragraph:
            return
        text_parts: list[str] = []
        hard = False
        for idx, raw in enumerate(paragraph):
            stripped = raw.strip()
            if stripped.endswith("\\") and not stripped.endswith("\\\\") and idx < len(paragraph) - 1:
                text_parts.append(stripped[:-1].rstrip() + "\n")
                hard = True
            else:
                text_parts.append(stripped + " ")
        text = "".join(text_parts).strip()
        blocks.append(Block("paragraph", parse_inlines(text), hard_breaks=hard))
        paragraph.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            flush_paragraph()
            i += 1
            continue
        if _PAGEBREAK.match(line):
            flush_paragraph()
            blocks.append(Block("page_break"))
            i += 1
            continue
        if stripped.startswith("$$"):
            flush_paragraph()
            rest = stripped[2:]
            if rest.rstrip().endswith("$$") and len(rest.strip()) >= 2:
                blocks.append(Block("math_block", latex=rest.rstrip()[:-2].strip()))
                i += 1
                continue
            body = [rest] if rest.strip() else []
            i += 1
            while i < len(lines) and "$$" not in lines[i]:
                body.append(lines[i])
                i += 1
            if i < len(lines):
                closing = lines[i].split("$$")[0]
                if closing.strip():
                    body.append(closing)
                i += 1
            latex = " ".join(b.strip() for b in body if b.strip())
            if latex:
                blocks.append(Block("math_block", latex=latex))
            continue
        heading = _HEADING.match(stripped)
        if heading:
            flush_paragraph()
            blocks.append(Block("heading", parse_inlines(heading.group(2).strip()), level=len(heading.group(1))))
            i += 1
            continue
        if _RULE.match(line) and not paragraph:
            blocks.append(Block("rule"))
            i += 1
            continue
        bullet = _BULLET.match(line) or _NUMBERED.match(line)
        if bullet:
            flush_paragraph()
            indent = len(bullet.group(1).replace("\t", "    "))
            marker = bullet.group(2)
            marker = f"{marker}." if marker.isdigit() else "-"
            blocks.append(Block("list_item", parse_inlines(bullet.group(3).strip()), level=indent // 2, marker=marker))
            i += 1
            continue
        paragraph.append(line)
        i += 1
    flush_paragraph()
    return Document(blocks)
