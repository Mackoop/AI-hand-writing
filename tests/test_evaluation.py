"""Evaluation tests: CER/WER, ratings, galleries."""

from __future__ import annotations

import numpy as np
import pytest

from handwriting.core.errors import DatasetValidationError, DependencyMissingError
from handwriting.evaluation.compare import gallery, original_vs_generated
from handwriting.evaluation.metrics import cer, corpus_rates, levenshtein, wer
from handwriting.evaluation.ocr import create_engine
from handwriting.evaluation.ratings import add_rating, summarize
from handwriting.models.glyph_backend import GlyphBackend


def test_levenshtein_cer_wer():
    assert levenshtein("kot", "kot") == 0
    assert levenshtein("kot", "kat") == 1
    assert levenshtein("", "abc") == 3
    assert cer("zażółć", "zazolc") == pytest.approx(4 / 6)
    assert cer("", "") == 0.0 and cer("", "x") == 1.0
    assert wer("ala ma kota", "ala ma psa") == pytest.approx(1 / 3)
    assert wer("ala ma kota", "ala kota") == pytest.approx(1 / 3)
    rates = corpus_rates([("ala", "ala"), ("kot", "kat")])
    assert rates.cer == pytest.approx(1 / 6) and rates.wer == pytest.approx(1 / 2) and rates.samples == 2
    assert "nie podobieństwo charakteru pisma" in rates.summary()


def test_ratings(ctx, profile):
    add_rating(ctx.db, profile.id, "glyph", "w1", 4)
    add_rating(ctx.db, profile.id, "glyph", "w2", 2, "zbyt równe")
    add_rating(ctx.db, profile.id, "ckpt_a", "w1", 5)
    with pytest.raises(ValueError):
        add_rating(ctx.db, profile.id, "glyph", "w3", 7)
    summary = {s.model_ref: s for s in summarize(ctx.db, profile.id)}
    assert summary["glyph"].count == 2 and summary["glyph"].mean == pytest.approx(3.0)
    assert summarize(ctx.db, profile.id)[0].model_ref == "ckpt_a"  # best first


def test_gallery_layout():
    a = np.full((40, 120), 255, np.uint8)
    b = np.zeros((64, 256, 3), np.float32)
    image = gallery([[a, b], [a, None]], ["słowo", "inne"], ["Oryginał", "Generacja"], cell_height=50)
    assert image.mode == "RGB" and image.height >= 2 * 50 + 28
    assert image.width > 170 + 2 * 120


def test_original_vs_generated_with_glyph_backend(ctx, prepared_profile, glyph_library):
    backend = GlyphBackend(library=glyph_library)
    backend.load_model()
    backend.load_writer_profile(prepared_profile.id)
    image, items = original_vs_generated(ctx, prepared_profile.id, backend, count=4, seed=3)
    assert len(items) == 4 and image.width > 200
    for item in items:
        assert item.original.ndim == 2 and item.generated.ndim == 2 and item.text


def test_original_vs_generated_requires_data(ctx, profile, glyph_library):
    backend = GlyphBackend(library=glyph_library)
    backend.load_model()
    backend.load_writer_profile(profile.id)
    with pytest.raises(DatasetValidationError):
        original_vs_generated(ctx, profile.id, backend)


def test_unknown_ocr_engine():
    with pytest.raises(DependencyMissingError):
        create_engine("nieistniejący")
