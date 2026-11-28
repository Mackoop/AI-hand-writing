"""Shared pytest fixtures.

All fixtures work offline. Synthetic data is rendered
with a regular font plus distortions — it exercises the pipelines, it is not
meant to look like real handwriting.
"""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from handwriting.core.config import AppConfig, PathsConfig
from handwriting.core.context import AppContext
from handwriting.generation.font_fallback import _font, find_font, render_char
from handwriting.generation.glyph_library import GlyphLibrary, GlyphVariant

SOURCE_ROOT = Path(__file__).resolve().parent.parent  # the checkout (tests may change HANDWRITING_HOME)
GLYPH_CHARS = "aąbcćdeęfghijklłmnńoóprsśtuwyzźżAĄBCĆDEĘFGHIJKLŁMNŃOÓPRSŚTUWYZŹŻ0123456789.,:;-()!?+=/"


@pytest.fixture()
def ctx(tmp_path: Path) -> AppContext:
    """Application context in an isolated temporary workspace."""
    (tmp_path / "configs").mkdir()
    config = AppConfig(paths=PathsConfig(
        data_dir=str(tmp_path / "data"), outputs_dir=str(tmp_path / "outputs"),
        logs_dir=str(tmp_path / "logs"), cache_dir=str(tmp_path / ".cache"),
    ))
    return AppContext(config, root=tmp_path)


@pytest.fixture()
def profile(ctx: AppContext):
    return ctx.profiles.create("Profil testowy")


def distort(alpha: np.ndarray, rng: np.random.Generator, strength: float = 0.06) -> np.ndarray:
    """Small random affine distortion to create distinct glyph variants."""
    h, w = alpha.shape
    src = np.float32([[0, 0], [w, 0], [0, h]])
    jitter = rng.normal(0, strength, size=(3, 2)) * np.array([w, h])
    dst = (src + jitter).astype(np.float32)
    matrix = cv2.getAffineTransform(src, dst)
    return cv2.warpAffine(alpha, matrix, (w, h), borderValue=0)


def make_library(x_height: float = 30.0, variants: int = 2, chars: str = GLYPH_CHARS, seed: int = 0) -> GlyphLibrary:
    rng = np.random.default_rng(seed)
    lib = GlyphLibrary()
    for ch in chars:
        for v in range(variants):
            ink = render_char(ch, x_height)
            alpha = np.pad(ink.alpha, 4)
            lib.add(GlyphVariant(f"{ch}_{v}", ch, distort(alpha, rng), ink.baseline + 4, x_height))
    return lib


@pytest.fixture(scope="session")
def glyph_library() -> GlyphLibrary:
    return make_library()


def render_text_page(lines: list[str], size: tuple[int, int] = (1240, 1754), font_px: int = 42,
                     rotation_deg: float = 0.0, ruled: bool = False, noise: float = 4.0, seed: int = 0,
                     line_gap: float = 2.2, margin: int = 110) -> Image.Image:
    """Render a synthetic 'scan' with text lines (font based)."""
    rng = np.random.default_rng(seed)
    img = Image.new("L", size, 245)
    draw = ImageDraw.Draw(img)
    font = _font(find_font(), font_px)
    y = margin + font_px
    pitch = int(font_px * line_gap)
    if ruled:
        for yy in range(margin, size[1] - margin, pitch):
            draw.line([(0, yy + int(font_px * 0.25)), (size[0], yy + int(font_px * 0.25))], fill=175, width=2)
    for text in lines:
        draw.text((margin, y), text, fill=25, font=font, anchor="ls")
        y += pitch
    arr = np.asarray(img, np.float32) + rng.normal(0, noise, size=(size[1], size[0]))
    out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    if rotation_deg:
        out = out.rotate(rotation_deg, resample=Image.Resampling.BICUBIC, fillcolor=245, expand=False)
    return out


@pytest.fixture()
def sample_page_image() -> Image.Image:
    return render_text_page(["Ala ma kota i psa", "Zażółć gęślą jaźń 123", "Notatki z wykładu"])


def assert_close(a: float, b: float, tol: float) -> None:
    assert math.isclose(a, b, abs_tol=tol), f"{a} != {b} (±{tol})"


PAGES = [
    ["Ala ma kota", "Zażółć gęślą jaźń", "notatki z wykładu"],
    ["granica funkcji", "pochodna jest ciągła", "wynik wynosi jeden"],
    ["suma szeregu", "całka oznaczona", "twierdzenie Taylora"],
]


def prepare_profile_data(ctx, profile, tmp_path: Path):
    """Import, segment, transcribe and approve three synthetic pages."""
    from handwriting.data.pipeline import DataPreparation

    prep = DataPreparation(ctx)
    for i, lines in enumerate(PAGES):
        path = tmp_path / f"page{i}.png"
        render_text_page(lines, seed=i).save(path)
        prep.import_paths(profile.id, [path])
    for page in ctx.repo.list_pages(profile.id):
        prep.process_page(page.id)
    samples = ctx.repo.list_samples(profile.id)
    texts = [t for lines in PAGES for t in lines]
    assert len(samples) == len(texts)
    for sample, text in zip(samples, texts):
        prep.set_transcription(sample.id, text)
        prep.set_status(sample.id, "approved")
    return profile


@pytest.fixture()
def prepared_profile(ctx, profile, tmp_path):
    return prepare_profile_data(ctx, profile, tmp_path)


def add_profile_glyphs(ctx, profile_id: str, chars: str = GLYPH_CHARS, x_height: float = 30.0) -> int:
    """Store font-rendered (distorted) glyphs in the profile's library."""
    from handwriting.data.pipeline import DataPreparation

    prep = DataPreparation(ctx)
    rng = np.random.default_rng(0)
    for ch in chars:
        ink = render_char(ch, x_height)
        alpha = distort(np.pad(ink.alpha, 4), rng)
        prep.add_glyph_from_image(profile_id, ch, 255 - alpha, baseline=ink.baseline + 4, x_height=x_height)
    return len(chars)


@pytest.fixture()
def glyph_profile(ctx, profile):
    add_profile_glyphs(ctx, profile.id)
    return profile
