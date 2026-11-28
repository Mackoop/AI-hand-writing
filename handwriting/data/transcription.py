"""Automatic transcription of line images with Claude (Anthropic API).

Optional and off by default (``transcription.enabled`` in the settings): it is
the only feature of the application that sends data outside this computer —
the images of the lines the user asks to transcribe go to the Anthropic API.
A result is only a proposal: it is saved as the line's transcription, but the
line stays unapproved until the user checks it.
"""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from handwriting.core.config import TranscriptionConfig
from handwriting.core.errors import DependencyMissingError, TranscriptionError
from handwriting.utils.text import collapse_whitespace, normalize_text

log = logging.getLogger(__name__)

SOURCE = "Claude"
KEY_HINT = ("Wklej klucz API w „Ustawienia → Rozpoznawanie pisma (Claude)” albo ustaw zmienną środowiskową "
            "ANTHROPIC_API_KEY. Klucz utworzysz na console.anthropic.com.")

SYSTEM_PROMPT = """\
You transcribe one line of handwritten notes, cut out of a scanned page. The notes are mostly in \
Polish, sometimes with English terms, numbers or mathematics.

The transcription becomes the training label of a handwriting model: the line image is cut into \
words at the spaces of your text, and each word crop is paired with the matching word. So the text \
must match the ink exactly, not what the writer meant:
- Copy letter by letter, with Polish diacritics (ą ć ę ł ń ó ś ź ż), capitalization, punctuation, \
abbreviations and spelling mistakes as written. Do not correct, complete, expand or translate anything.
- Put a single space exactly where the writer left a visible gap between words. Punctuation touching \
a word stays attached to it ("handlu:"). A dash, arrow or bullet standing on its own is a separate \
word; write an arrow as "->".
- Write "?" in place of a character you cannot read.
- If the line is mathematical (an equation or formula), set content_type to "math" and give it as \
LaTeX without $ delimiters.
- The top or bottom edge may show cut-off pieces of neighbouring lines; ignore them.
- Set legible to false and text to an empty string when the image is not one line of writing: no \
handwriting, only a drawing, diagram, grid or scribble, or a large fragment with several lines or a \
whole page (a failed line cut)."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "text": {"type": "string"},
        "content_type": {"type": "string", "enum": ["text", "math"]},
        "legible": {"type": "boolean"},
    },
    "required": ["text", "content_type", "legible"],
    "additionalProperties": False,
}

# Models that accept server-side refusal fallbacks (``fallbacks: "default"``).
_FALLBACK_MODELS = ("claude-opus-5",)
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Largest image the models read at full resolution (bigger ones are downscaled by the API, and
# images over 8000 px are rejected) — scans at 600 dpi give line crops ~5000 px wide.
MAX_LONG_EDGE = 2576
MAX_PIXELS = 3_750_000


def fit_for_api(image: np.ndarray) -> np.ndarray:
    """Downscale a line image to the vision limits of the models (never upscales)."""
    h, w = image.shape[:2]
    scale = min(1.0, MAX_LONG_EDGE / max(h, w), (MAX_PIXELS / (h * w)) ** 0.5)
    if scale >= 1.0:
        return image
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA)


@dataclass
class LineTranscription:
    text: str
    content_type: str  # text | math
    legible: bool


class ClaudeTranscriber:
    """Transcribes line images; one API request per line, several in parallel."""

    def __init__(self, config: TranscriptionConfig, client: Any = None) -> None:
        if client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise DependencyMissingError("Brak pakietu anthropic (rozpoznawanie pisma przez Claude).",
                                             hint='pip install -e ".[claude]"') from exc
            client = anthropic.Anthropic(api_key=config.api_key or None, max_retries=4)
        self.client = client
        self.config = config

    def transcribe(self, image: np.ndarray) -> LineTranscription:
        """Transcribe one grayscale line image.

        Raises:
            TranscriptionError: API or response problem (``fatal`` when retrying other lines is pointless).
        """
        ok, png = cv2.imencode(".png", fit_for_api(image))
        if not ok:
            raise TranscriptionError("Nie udało się zakodować obrazu linii.")
        params: dict[str, Any] = {
            "model": self.config.model,
            "max_tokens": 16000,
            "system": SYSTEM_PROMPT,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self.config.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                             "data": base64.standard_b64encode(png.tobytes()).decode("ascii")}},
                {"type": "text", "text": "Transcribe this line."},
            ]}],
        }
        if self.config.model in _FALLBACK_MODELS:
            params.update(betas=[_FALLBACK_BETA], fallbacks="default")
        response = self._create(params)
        if response.stop_reason == "refusal":
            raise TranscriptionError("Claude odmówił przepisania tej linii.")
        if response.stop_reason == "max_tokens":
            raise TranscriptionError("Odpowiedź Claude została ucięta — spróbuj ponownie.")
        text = next((b.text for b in response.content if b.type == "text"), None)
        try:
            data = json.loads(text or "")
        except json.JSONDecodeError as exc:
            raise TranscriptionError("Claude zwrócił odpowiedź w nieoczekiwanym formacie.") from exc
        return LineTranscription(
            text=collapse_whitespace(normalize_text(str(data.get("text", "")), typographic=False)),
            content_type="math" if data.get("content_type") == "math" else "text",
            legible=bool(data.get("legible")) and bool(str(data.get("text", "")).strip()),
        )

    def transcribe_many(self, items: list[tuple[str, np.ndarray]]
                        ) -> Iterator[tuple[str, LineTranscription | TranscriptionError]]:
        """Transcribe ``(key, image)`` pairs in parallel, yielding results as they finish.

        Raises:
            TranscriptionError: on the first ``fatal`` error; lines not sent yet are cancelled.
        """
        with ThreadPoolExecutor(max_workers=self.config.parallel_requests) as pool:
            futures = {pool.submit(self.transcribe, image): key for key, image in items}
            try:
                for future in as_completed(futures):
                    try:
                        yield futures[future], future.result()
                    except TranscriptionError as exc:
                        if exc.fatal:
                            raise
                        yield futures[future], exc
            finally:
                for future in futures:
                    future.cancel()

    def _create(self, params: dict[str, Any]) -> Any:
        import anthropic

        try:
            return self.client.beta.messages.create(**params)
        except TypeError as exc:  # the SDK found no API key / auth token / profile
            if "authentication" not in str(exc):
                raise
            raise TranscriptionError("Brak klucza API Anthropic.", hint=KEY_HINT, fatal=True) from exc
        except anthropic.AuthenticationError as exc:
            raise TranscriptionError("Klucz API Anthropic jest nieprawidłowy.", hint=KEY_HINT, fatal=True) from exc
        except anthropic.PermissionDeniedError as exc:
            raise TranscriptionError(f"Brak uprawnień do modelu {params['model']}.", fatal=True,
                                     hint="Sprawdź klucz albo wybierz inny model w Ustawieniach.") from exc
        except anthropic.RateLimitError as exc:
            raise TranscriptionError("Przekroczono limit zapytań do API mimo ponawiania.", fatal=True,
                                     hint="Odczekaj chwilę albo zmniejsz liczbę równoległych zapytań w Ustawieniach.") from exc
        except anthropic.BadRequestError as exc:
            message = str(getattr(exc, "message", exc))
            if "credit" in message.lower():
                raise TranscriptionError("Brak środków na koncie API Anthropic.", fatal=True,
                                         hint="Doładuj konto na console.anthropic.com (Billing).") from exc
            # usually caused by this line's image — the other lines can still succeed
            raise TranscriptionError(f"API odrzuciło zapytanie: {message}") from exc
        except anthropic.APIConnectionError as exc:
            raise TranscriptionError("Brak połączenia z API Anthropic.", fatal=True,
                                     hint="Sprawdź połączenie z internetem.") from exc
        except anthropic.APIStatusError as exc:
            log.warning("Błąd API przy rozpoznawaniu linii (request id %s): %s",
                        getattr(exc, "request_id", None), exc)
            raise TranscriptionError(f"Błąd serwera API ({exc.status_code}) — spróbuj ponownie później.") from exc
