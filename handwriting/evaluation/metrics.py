"""CER / WER.

IMPORTANT: CER and WER measure whether the generated text is *legible and
correct as content* (as read by an OCR/HTR model or a person). They do NOT
measure how similar the handwriting style is to the user's writing — a
perfectly legible generic handwriting gets CER 0. Style similarity is judged
with manual ratings and visual comparisons (see :mod:`handwriting.evaluation.compare`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from handwriting.utils.text import split_words


def levenshtein(a: Sequence, b: Sequence) -> int:
    """Edit distance between two sequences (insert/delete/substitute = 1)."""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate = edits / reference length."""
    if not reference:
        return 0.0 if not hypothesis else 1.0
    return levenshtein(reference, hypothesis) / len(reference)


def wer(reference: str, hypothesis: str) -> float:
    """Word error rate = word edits / number of reference words."""
    ref, hyp = split_words(reference), split_words(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return levenshtein(ref, hyp) / len(ref)


@dataclass
class ErrorRates:
    cer: float
    wer: float
    samples: int

    def summary(self) -> str:
        return (f"CER {self.cer:.1%}, WER {self.wer:.1%} (n={self.samples}) — poprawność treści, "
                "nie podobieństwo charakteru pisma")


def corpus_rates(pairs: Sequence[tuple[str, str]]) -> ErrorRates:
    """Micro-averaged CER/WER over (reference, hypothesis) pairs."""
    char_edits = sum(levenshtein(r, h) for r, h in pairs)
    char_total = sum(len(r) for r, _ in pairs)
    word_edits = sum(levenshtein(split_words(r), split_words(h)) for r, h in pairs)
    word_total = sum(len(split_words(r)) for r, _ in pairs)
    return ErrorRates(char_edits / max(char_total, 1), word_edits / max(word_total, 1), len(pairs))
