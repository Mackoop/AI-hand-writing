"""Character sets used for coverage analysis, worksheets and validation."""

from __future__ import annotations

from dataclasses import dataclass

POLISH_LOWER = "aąbcćdeęfghijklłmnńoóprsśtuwyzźż"
POLISH_UPPER = "AĄBCĆDEĘFGHIJKLŁMNŃOÓPRSŚTUWYZŹŻ"
# Letters that are not part of the Polish alphabet but appear in notes
# (foreign words, variable names, units).
EXTRA_LATIN_LOWER = "qvx"
EXTRA_LATIN_UPPER = "QVX"
DIGITS = "0123456789"
PUNCTUATION = ".,:;!?-'\"…/"
BRACKETS = "()[]{}"
MATH_SYMBOLS = "+−=<>≤≥≠≈±×÷·∞∫∑∏√∂∇∈∉⊂⊆∪∩∀∃→←⇒⇔|%°"
GREEK_LOWER = "αβγδεζηθικλμνξπρστυφχψω"
GREEK_UPPER = "ΓΔΘΛΞΠΣΦΨΩ"

POLISH_DIACRITICS = "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ"

# Characters whose ink normally goes below the baseline.
DESCENDER_CHARS = frozenset("gjpqyąęĄĘ,;ςβζξφψμ")

@dataclass(frozen=True)
class CharCategory:
    """A named group of characters shown in coverage reports and worksheets."""

    key: str
    label: str
    chars: str


CATEGORIES: tuple[CharCategory, ...] = (
    CharCategory("lower", "Małe litery", POLISH_LOWER),
    CharCategory("upper", "Wielkie litery", POLISH_UPPER),
    CharCategory("extra_latin", "Litery spoza alfabetu polskiego (q, v, x)", EXTRA_LATIN_LOWER + EXTRA_LATIN_UPPER),
    CharCategory("digits", "Cyfry", DIGITS),
    CharCategory("punctuation", "Interpunkcja", PUNCTUATION),
    CharCategory("brackets", "Nawiasy", BRACKETS),
    CharCategory("math", "Symbole matematyczne", MATH_SYMBOLS),
    CharCategory("greek", "Litery greckie", GREEK_LOWER + GREEK_UPPER),
)


def all_supported_chars() -> str:
    """All characters the application knows about (deduplicated, stable order)."""
    seen: dict[str, None] = {}
    for cat in CATEGORIES:
        for ch in cat.chars:
            seen.setdefault(ch, None)
    return "".join(seen)


SUPPORTED_CHARS: frozenset[str] = frozenset(all_supported_chars()) | frozenset(" ")


def category_of(char: str) -> str | None:
    """Return the category key for a character or ``None`` if unknown."""
    for cat in CATEGORIES:
        if char in cat.chars:
            return cat.key
    return None


def glyph_lookup_candidates(char: str) -> list[str]:
    """Characters that may be used to render ``char`` (itself first).

    Only typographic equivalents are listed here — never case changes or
    different letters, which would silently alter the text.
    """
    candidates = [char]
    if char in ("-", "−", "–", "—"):
        candidates += [c for c in ("-", "−", "–") if c not in candidates]
    elif char in ("·", "⋅", "*"):
        candidates += [c for c in ("·", "⋅", ".") if c not in candidates]
    elif char in ('"', "„", "”", "“"):
        candidates += [c for c in ('"', "„", "”") if c not in candidates]
    elif char in ("'", "’", "‘"):
        candidates += [c for c in ("'", "’") if c not in candidates]
    elif char == "×":
        candidates.append("x")
    return candidates


def unsupported_chars(text: str) -> set[str]:
    """Characters of ``text`` that are outside :data:`SUPPORTED_CHARS`."""
    return {c for c in text if c not in SUPPORTED_CHARS and not c.isspace()}


# Polish letters with diacritics described as base letter + mark. Used by the
# glyph backend when a variant with diacritic is missing (always with a warning).
DIACRITIC_DECOMPOSITION: dict[str, tuple[str, str]] = {
    "ą": ("a", "ogonek"), "ę": ("e", "ogonek"), "Ą": ("A", "ogonek"), "Ę": ("E", "ogonek"),
    "ć": ("c", "acute"), "ń": ("n", "acute"), "ó": ("o", "acute"), "ś": ("s", "acute"), "ź": ("z", "acute"),
    "Ć": ("C", "acute"), "Ń": ("N", "acute"), "Ó": ("O", "acute"), "Ś": ("S", "acute"), "Ź": ("Z", "acute"),
    "ż": ("z", "dot"), "Ż": ("Z", "dot"),
    "ł": ("l", "stroke"), "Ł": ("L", "stroke"),
}
