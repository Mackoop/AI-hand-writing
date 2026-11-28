"""Text helpers shared by data preparation and generation."""

from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")

# Typographic characters that users paste from word processors, mapped to the
# characters that actually appear in handwriting samples.
_TYPOGRAPHIC = str.maketrans(
    {
        "„": '"',  # „
        "”": '"',  # ”
        "“": '"',  # “
        "’": "'",  # ’
        "‘": "'",  # ‘
        "–": "-",  # –
        "—": "-",  # —
        " ": " ",  # nbsp
        "…": "...",  # …
    }
)


def normalize_text(text: str, typographic: bool = True) -> str:
    """NFC-normalize text and optionally map typographic punctuation to ASCII."""
    text = unicodedata.normalize("NFC", text)
    if typographic:
        text = text.translate(_TYPOGRAPHIC)
    return text


def collapse_whitespace(text: str) -> str:
    """Replace runs of whitespace with single spaces and strip."""
    return _WS.sub(" ", text).strip()


def split_words(text: str) -> list[str]:
    """Split a transcription into words (whitespace separated)."""
    return [w for w in _WS.split(text.strip()) if w]


def visible_chars(text: str) -> list[str]:
    """Return non-whitespace characters of a text."""
    return [c for c in text if not c.isspace()]
