"""Adaptive, touch-first collection of handwriting training samples.

The prompt scheduler deliberately mixes ordinary Polish writing with notation
that is otherwise rare in notes.  Every saved item becomes a regular approved
``Sample`` and also keeps the original timed/pressure-aware strokes so future
online-handwriting models can reuse the same session.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
from dataclasses import dataclass
from typing import Any, Iterable

import numpy as np
from PIL import Image

from handwriting.core.charset import CATEGORIES
from handwriting.core.context import AppContext
from handwriting.core.errors import DataImportError
from handwriting.core.ink import estimate_metrics
from handwriting.data.coverage import analyze_coverage
from handwriting.data.pipeline import DataPreparation
from handwriting.utils.fs import atomic_write_text, new_id
from handwriting.utils.images import save_png, save_thumbnail


@dataclass(frozen=True)
class CategorySpec:
    label: str
    target: int
    kind: str


CATEGORY_SPECS: dict[str, CategorySpec] = {
    "lowercase": CategorySpec("Małe litery", 12, "text"),
    "uppercase": CategorySpec("Wielkie litery", 10, "text"),
    "digits": CategorySpec("Cyfry i liczby", 12, "text"),
    "punctuation": CategorySpec("Interpunkcja i nawiasy", 8, "text"),
    "words": CategorySpec("Słowa", 24, "text"),
    "sentences": CategorySpec("Zdania", 24, "text"),
    "arithmetic": CategorySpec("Działania", 18, "math"),
    "fractions_roots": CategorySpec("Ułamki, potęgi i pierwiastki", 16, "math"),
    "algebra": CategorySpec("Algebra i równania", 18, "math"),
    "functions": CategorySpec("Funkcje", 14, "math"),
    "calculus": CategorySpec("Analiza matematyczna", 14, "math"),
    "matrices": CategorySpec("Macierze i wektory", 12, "math"),
    "sets_logic": CategorySpec("Zbiory i logika", 12, "math"),
    "greek": CategorySpec("Litery greckie", 10, "math"),
    "geometry_units": CategorySpec("Geometria i jednostki", 10, "math"),
}


@dataclass(frozen=True)
class WritingPrompt:
    key: str
    category: str
    title: str
    instruction: str
    transcription: str
    display: str
    content_type: str
    target_chars: str
    lines: int = 1

    @property
    def category_label(self) -> str:
        return CATEGORY_SPECS[self.category].label


def _prompt(category: str, key: str, text: str, *, title: str | None = None,
            instruction: str = "Przepisz dokładnie, zachowując odstępy.",
            display: str | None = None, target_chars: str | None = None,
            lines: int = 1) -> WritingPrompt:
    kind = CATEGORY_SPECS[category].kind
    return WritingPrompt(
        key=f"{category}:{key}", category=category,
        title=title or CATEGORY_SPECS[category].label, instruction=instruction,
        transcription=text, display=display or text, content_type=kind,
        target_chars=target_chars if target_chars is not None else text,
        lines=lines,
    )


WORDS = (
    "gęślą", "jaźń", "żółty", "źródło", "łąka", "ćwiczenie", "później", "krócej",
    "współczynnik", "przybliżenie", "równoległy", "najwyższy", "bezwzględny", "ciągłość",
    "szczęście", "książka", "wędrówka", "różnica", "przestrzeń", "wyjątek", "prędkość",
    "objętość", "doświadczenie", "właściwość", "północ", "rzeźba", "źdźbło", "chrząszcz",
    "quiz", "vector", "maximum", "example",
)

SENTENCES = (
    "Zażółć gęślą jaźń, póki trwa cichy wieczór.",
    "Pchnąć w tę łódź jeża lub ośm skrzyń fig.",
    "Mężny bądź, chroń pułk twój i sześć flag.",
    "Jutro o 8:45 zapiszę krótką, ważną uwagę.",
    "Wynik doświadczenia był różny od oczekiwanego.",
    "Czy wartość rośnie, maleje, czy pozostaje stała?",
    "Prędkość pociągu wynosiła około 72 km/h.",
    "Niech każdy przykład ma numer, opis i rozwiązanie.",
    "Współczynnik zależy od długości oraz temperatury.",
    "Najpierw sprawdź założenia; później oblicz wynik.",
    "W notatkach używam nawiasów (okrągłych) i [kwadratowych].",
    "To zdanie zawiera: przecinek, średnik; pytajnik? i wykrzyknik!",
    "Quo vadis? Xavier wybrał quiz z wyjątkowo trudnym pytaniem.",
    "Źdźbło trawy kołysało się tuż przy brzegu rzeki.",
    "Liczba 1 024,75 jest większa niż 999,5.",
)

MATH_BANK: tuple[tuple[str, str, str, str], ...] = (
    ("arithmetic", "a1", r"47+38=85", "+=47385"),
    ("arithmetic", "a2", r"120-37=83", "−-=1203783"),
    ("arithmetic", "a3", r"12\cdot 8=96", "·×=12896"),
    ("arithmetic", "a4", r"144:12=12", ":÷=14412"),
    ("arithmetic", "a5", r"(18+6)\cdot 3=72", "()+·=186372"),
    ("arithmetic", "a6", r"-7+15-4=4", "−+-=71544"),
    ("arithmetic", "a7", r"2,5+0,75=3,25", ",+=250753"),
    ("arithmetic", "a8", r"35\%=0,35", "%=035"),
    ("fractions_roots", "f1", r"\frac{3}{4}+\frac{5}{8}=\frac{11}{8}", "345811+/="),
    ("fractions_roots", "f2", r"\sqrt{49}=7", "√497="),
    ("fractions_roots", "f3", r"\sqrt[3]{27}=3", "√327="),
    ("fractions_roots", "f4", r"2^5=32", "2532^="),
    ("fractions_roots", "f5", r"a^{-2}=\frac{1}{a^2}", "a−21^=/"),
    ("fractions_roots", "f6", r"\sqrt{a^2+b^2}", "√a2+b^"),
    ("fractions_roots", "f7", r"\frac{x+1}{x-1}", "x1+−/"),
    ("algebra", "e1", r"2x+7=19", "x+="),
    ("algebra", "e2", r"x^2-5x+6=0", "x^2−+=0"),
    ("algebra", "e3", r"\begin{cases}x+y=7\\2x-y=5\end{cases}", "xy{}+−=725"),
    ("algebra", "e4", r"|2x-3|\leq 7", "|x−≤"),
    ("algebra", "e5", r"a_n=a_1+(n-1)r", "anr_1+=()−"),
    ("algebra", "e6", r"\Delta=b^2-4ac", "Δb2−4ac="),
    ("functions", "fn1", r"f(x)=2x^2-3x+1", "fx()=2−3+1^"),
    ("functions", "fn2", r"g(x)=\frac{1}{x+2}", "gx()=1/2+"),
    ("functions", "fn3", r"y=\sin x+\cos x", "y=sinx+cos"),
    ("functions", "fn4", r"\log_2 8=3", "log_283="),
    ("functions", "fn5", r"f:\mathbb{R}\to\mathbb{R}", "f:R→R"),
    ("calculus", "c1", r"\lim_{x\to 0}\frac{\sin x}{x}=1", "limx→0sin/="),
    ("calculus", "c2", r"f'(x)=3x^2-2x", "f'x()=3^2−"),
    ("calculus", "c3", r"\int_0^1 x^2\,dx=\frac{1}{3}", "∫01x2d=/3^_"),
    ("calculus", "c4", r"\sum_{k=1}^{n}k=\frac{n(n+1)}{2}", "Σk1n=()/2+^_"),
    ("calculus", "c5", r"\frac{\partial f}{\partial x}", "∂fx/"),
    ("matrices", "m1", r"A=\begin{bmatrix}1&2\\3&4\end{bmatrix}", "A=[]1234="),
    ("matrices", "m2", r"\det A=ad-bc", "detA=ad−bc"),
    ("matrices", "m3", r"\vec{v}=\begin{bmatrix}x\\y\\z\end{bmatrix}", "v=xyz[]"),
    ("matrices", "m4", r"A^{-1}A=I", "A−1=I^"),
    ("matrices", "m5", r"\begin{pmatrix}a&b\\c&d\end{pmatrix}", "()abcd"),
    ("sets_logic", "s1", r"A\cup B\subseteq C", "A∪B⊆C"),
    ("sets_logic", "s2", r"x\in A\cap B", "x∈A∩B"),
    ("sets_logic", "s3", r"\forall x\in\mathbb{R}\;\exists y>x", "∀x∈R∃y>"),
    ("sets_logic", "s4", r"p\Rightarrow q\Leftrightarrow \neg q\Rightarrow\neg p", "p⇒q⇔¬"),
    ("sets_logic", "s5", r"A\setminus B=\{x:x\in A\land x\notin B\}", "AB={x:∈∉∧}"),
    ("greek", "g1", r"\alpha+\beta=\gamma", "αβγ+="),
    ("greek", "g2", r"\Delta x=\varepsilon", "Δx=ε"),
    ("greek", "g3", r"\theta,\lambda,\mu,\pi,\rho,\sigma", "θλμπρσ,"),
    ("greek", "g4", r"\Omega=2\pi f", "Ω=2πf"),
    ("greek", "g5", r"\phi\approx\frac{1+\sqrt5}{2}", "φ≈1+√5/2"),
    ("geometry_units", "u1", r"P=\pi r^2", "P=πr2^"),
    ("geometry_units", "u2", r"V=\frac{4}{3}\pi r^3", "V=4/3πr^"),
    ("geometry_units", "u3", r"a^2+b^2=c^2", "a2+b2=c2^"),
    ("geometry_units", "u4", r"\alpha=45^\circ", "α=45°^"),
    ("geometry_units", "u5", r"v=72\;\mathrm{km/h}", "v=72km/h"),
)


def _character_candidates(coverage: dict[str, int]) -> list[WritingPrompt]:
    mapping = {
        "lower": "lowercase", "upper": "uppercase", "digits": "digits",
        "punctuation": "punctuation", "brackets": "punctuation", "greek": "greek",
    }
    result: list[WritingPrompt] = []
    for char_category in CATEGORIES:
        category = mapping.get(char_category.key)
        if category is None:
            continue
        chars = list(dict.fromkeys(char_category.chars))
        source_order = {ch: index for index, ch in enumerate(chars)}
        chars.sort(key=lambda ch: (coverage.get(ch, 0), source_order[ch]))
        for offset in range(0, min(len(chars), 24), 6):
            group = chars[offset:offset + 6]
            if not group:
                continue
            shown = "   ".join(group + group)
            digest = hashlib.sha1("".join(group).encode("utf-8")).hexdigest()[:8]
            result.append(_prompt(
                category, f"chars-{char_category.key}-{digest}", shown,
                title=f"{char_category.label} — warianty",
                instruction="Napisz każdy znak dwa razy. Nie łącz znaków ze sobą.",
                target_chars="".join(group),
            ))
    return result


def prompt_candidates(char_counts: dict[str, int]) -> list[WritingPrompt]:
    prompts = _character_candidates(char_counts)
    for i, chunk_start in enumerate(range(0, len(WORDS), 4)):
        words = WORDS[chunk_start:chunk_start + 4]
        prompts.append(_prompt("words", f"w{i}", "   ".join(words),
                               instruction="Napisz słowa swobodnie, pozostawiając wyraźne odstępy."))
    for i, sentence in enumerate(SENTENCES):
        prompts.append(_prompt("sentences", f"z{i}", sentence,
                               instruction="Przepisz całe zdanie naturalnym pismem.", lines=2))
    for category, key, latex, chars in MATH_BANK:
        prompts.append(_prompt(category, key, latex, display=latex, target_chars=chars,
                               instruction="Przepisz wzór odręcznie; zachowaj poziomy, indeksy i kreski.",
                               lines=2 if category in {"matrices", "algebra"} and "begin" in latex else 1))
    return prompts


def _char_counts(ctx: AppContext, profile_id: str) -> dict[str, int]:
    report = analyze_coverage(ctx.repo, profile_id, rare_threshold=3)
    return {item.char: item.total for category in report.categories for item in category.chars}


def choose_next_prompt(ctx: AppContext, profile_id: str, mode: str = "all") -> WritingPrompt:
    """Choose the prompt that fills the largest current coverage gap."""
    counts = _char_counts(ctx, profile_id)
    history = ctx.repo.guided_capture_counts(profile_id)
    candidates = prompt_candidates(counts)
    # LaTeX commands (for example ``\sqrt``) are intentionally removed by the
    # generic coverage report.  Guided prompts know which visible symbols were
    # actually requested, so fold that information back into this scheduler.
    for candidate in candidates:
        repetitions = history["prompts"].get(candidate.key, {}).get("saved", 0)
        if candidate.content_type == "math" and repetitions:
            for char in candidate.target_chars:
                if not char.isspace():
                    counts[char] = counts.get(char, 0) + repetitions
    if mode in ("text", "math"):
        candidates = [p for p in candidates if p.content_type == mode]
    if not candidates:
        raise DataImportError("Brak zadań dla wybranego trybu.")

    def score(prompt: WritingPrompt) -> tuple[float, str]:
        spec = CATEGORY_SPECS[prompt.category]
        category_saved = history["categories"].get(prompt.category, {}).get("saved", 0)
        category_gap = max(0.0, (spec.target - category_saved) / max(1, spec.target))
        unique = set(c for c in prompt.target_chars if not c.isspace())
        desired = 6 if prompt.content_type == "math" else 4
        char_gap = sum(max(0, desired - counts.get(ch, 0)) for ch in unique) / max(1, len(unique))
        usage = history["prompts"].get(prompt.key, {})
        value = 80.0 * category_gap + 7.0 * char_gap - 28.0 * usage.get("saved", 0) - 3.0 * usage.get("skipped", 0)
        # Stable tie breaker keeps the queue deterministic for a given profile.
        tie = hashlib.sha1(f"{profile_id}:{prompt.key}".encode()).hexdigest()
        return value, tie

    return max(candidates, key=score)


def collection_progress(ctx: AppContext, profile_id: str) -> list[dict[str, Any]]:
    history = ctx.repo.guided_capture_counts(profile_id)
    rows = []
    for key, spec in CATEGORY_SPECS.items():
        saved = history["categories"].get(key, {}).get("saved", 0)
        rows.append({
            "key": key, "label": spec.label, "kind": spec.kind, "saved": saved,
            "target": spec.target, "fraction": min(1.0, saved / max(1, spec.target)),
        })
    return rows


def recommended_total() -> int:
    return sum(spec.target for spec in CATEGORY_SPECS.values())


class GuidedCaptureService:
    MAX_IMAGE_BYTES = 12 * 1024 * 1024
    MAX_POINTS = 120_000

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.repo = ctx.repo

    @staticmethod
    def _sanitize_strokes(value: Any) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            raise DataImportError("Nieprawidłowy zapis pociągnięć.")
        clean: list[dict[str, Any]] = []
        try:
            for stroke in value:
                if not isinstance(stroke, dict) or not isinstance(stroke.get("points"), list):
                    raise ValueError
                points = [{
                    "x": round(float(point["x"]), 3),
                    "y": round(float(point["y"]), 3),
                    "p": round(min(1.0, max(0.0, float(point.get("p", 0.5)))), 4),
                    "t": max(0, int(point.get("t", 0))),
                } for point in stroke["points"] if isinstance(point, dict)]
                clean.append({
                    "pointer": str(stroke.get("pointer", "unknown"))[:16],
                    "width": round(min(12.0, max(1.0, float(stroke.get("width", 3.5)))), 2),
                    "points": points,
                })
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise DataImportError("Nieprawidłowe punkty pociągnięcia.") from exc
        return clean

    @staticmethod
    def _decode_image(data_url: str) -> Image.Image:
        prefix = "data:image/png;base64,"
        if not isinstance(data_url, str) or not data_url.startswith(prefix):
            raise DataImportError("Płótno nie zwróciło poprawnego obrazu PNG.")
        try:
            raw = base64.b64decode(data_url[len(prefix):], validate=True)
        except (ValueError, TypeError) as exc:
            raise DataImportError("Nie udało się odczytać obrazu z płótna.") from exc
        if not raw or len(raw) > GuidedCaptureService.MAX_IMAGE_BYTES:
            raise DataImportError("Obraz z płótna jest pusty albo zbyt duży.")
        try:
            image = Image.open(io.BytesIO(raw)).convert("L")
            image.load()
        except Exception as exc:
            raise DataImportError("Nie udało się otworzyć obrazu z płótna.") from exc
        if image.width < 32 or image.height < 32 or image.width > 5000 or image.height > 3000:
            raise DataImportError("Nieprawidłowy rozmiar obrazu z płótna.")
        return image

    @staticmethod
    def _trim(image: Image.Image, margin: int = 28) -> Image.Image:
        gray = np.asarray(image, dtype=np.uint8)
        ys, xs = np.where(gray < 245)
        if not len(xs):
            raise DataImportError("Płótno jest puste — napisz coś przed zapisem.")
        x0, x1 = max(0, int(xs.min()) - margin), min(image.width, int(xs.max()) + margin + 1)
        y0, y1 = max(0, int(ys.min()) - margin), min(image.height, int(ys.max()) + margin + 1)
        return image.crop((x0, y0, x1, y1))

    def save(self, profile_id: str, prompt: WritingPrompt, payload: dict[str, Any]):
        self.ctx.profiles.get(profile_id)
        strokes = self._sanitize_strokes(payload.get("strokes") or [])
        point_count = sum(len(s.get("points", [])) for s in strokes if isinstance(s, dict))
        if point_count <= 0:
            raise DataImportError("Płótno jest puste — napisz coś przed zapisem.")
        if point_count > self.MAX_POINTS:
            raise DataImportError("Próbka ma zbyt wiele punktów; wyczyść płótno i napisz ją ponownie.")

        image = self._trim(self._decode_image(payload.get("image", "")))
        gray = np.asarray(image, dtype=np.uint8)
        ink = 255 - gray
        baseline, x_height = estimate_metrics(ink, threshold=24)
        paths = self.ctx.workspace.profile_paths(profile_id).ensure()
        file_key = new_id("guided")
        image_path = paths.lines / f"{file_key}.png"
        thumb_path = paths.thumbnails / f"{file_key}.jpg"
        ink_path = paths.captures / f"{file_key}.json"
        save_png(image, image_path)
        save_thumbnail(image, thumb_path, 480)

        raw_record = {
            "version": 1, "prompt_key": prompt.key, "category": prompt.category,
            "transcription": prompt.transcription, "content_type": prompt.content_type,
            "canvas": {"width": payload.get("width", 0), "height": payload.get("height", 0)},
            "duration_ms": payload.get("duration_ms", 0), "strokes": strokes,
        }
        atomic_write_text(ink_path, json.dumps(raw_record, ensure_ascii=False, separators=(",", ":")))
        sample = None
        try:
            sample = self.repo.add_sample(
                profile_id, None, 0, image_path, (0, 0, image.width, image.height), thumb_path,
                baseline, x_height, prompt.transcription, prompt.content_type, "approved",
                "guided_capture", notes=f"prompt={prompt.key}",
            )
            if prompt.content_type == "text":
                DataPreparation(self.ctx).update_words(sample)
            pressure_used = bool(payload.get("pressure_used"))
            return self.repo.add_guided_capture(
                profile_id=profile_id, sample_id=sample.id, prompt_key=prompt.key,
                category=prompt.category, prompt_title=prompt.title,
                transcription=prompt.transcription, content_type=prompt.content_type,
                action="saved", ink_path=ink_path, canvas_width=int(payload.get("width", 0)),
                canvas_height=int(payload.get("height", 0)), stroke_count=len(strokes),
                point_count=point_count, duration_ms=max(0, int(payload.get("duration_ms", 0))),
                pressure_used=pressure_used,
                metadata={"pointer_types": sorted(set(str(s.get("pointer", "unknown")) for s in strokes if isinstance(s, dict)))},
            )
        except Exception:
            if sample is not None:
                self.repo.delete_sample(sample.id)
            else:
                image_path.unlink(missing_ok=True)
                thumb_path.unlink(missing_ok=True)
            ink_path.unlink(missing_ok=True)
            raise

    def skip(self, profile_id: str, prompt: WritingPrompt) -> None:
        self.repo.add_guided_capture(
            profile_id=profile_id, prompt_key=prompt.key, category=prompt.category,
            prompt_title=prompt.title, transcription=prompt.transcription,
            content_type=prompt.content_type, action="skipped",
        )


def chars_with_low_coverage(ctx: AppContext, profile_id: str, limit: int = 12) -> list[str]:
    counts = _char_counts(ctx, profile_id)
    return sorted(counts, key=lambda ch: (counts[ch], ch))[:limit]


def category_filter_options() -> Iterable[tuple[str, str]]:
    return (("all", "Pełny program"), ("text", "Tylko tekst"), ("math", "Tylko matematyka"))
