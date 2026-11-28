"""CLI tests (``python -m handwriting.cli``) in an isolated project root."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from handwriting.cli import main
from handwriting.core.context import load_app_context

from .conftest import PAGES, SOURCE_ROOT, add_profile_glyphs, prepare_profile_data, render_text_page

EXAMPLE = SOURCE_ROOT / "examples" / "notatka.md"


@pytest.fixture()
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDWRITING_HOME", str(tmp_path))  # restored after the test
    return tmp_path


def run(root: Path, *argv: str) -> int:
    return main(["--root", str(root), *argv])


def test_help_and_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for command in ("app", "profile", "prepare", "sheet", "glyphs", "evaluate", "generate", "math", "diagnose", "star"):
        assert command in out
    for removed in ("train", "jobs", "weights"):
        assert f"    {removed} " not in out


def test_star_command_gives_browser_steps(capsys):
    assert main(["star"]) == 0
    out = capsys.readouterr().out
    assert "github.com/Mackoop/AI-hand-writing" in out and "Star" in out


def test_module_entry_points(root):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for module in ("handwriting", "handwriting.cli"):
        result = subprocess.run([sys.executable, "-m", module, "--version"], capture_output=True, text=True,
                                encoding="utf-8", env=env, timeout=120)
        assert result.returncode == 0 and "ai-hand-writing" in result.stdout


def test_profile_commands(root, capsys):
    assert run(root, "profile", "create", "Moje Pismo") == 0
    assert run(root, "profile", "list") == 0
    assert "moje_pismo" in capsys.readouterr().out
    assert run(root, "profile", "rename", "moje_pismo", "Pismo 2") == 0
    assert run(root, "profile", "delete", "moje_pismo", "--permanent") == 1  # no confirmation → refused
    assert run(root, "profile", "delete", "moje_pismo") == 0
    assert any((root / "data" / "trash").iterdir())  # moved to trash, not removed
    assert run(root, "profile", "list") == 0
    assert "Brak profili" in capsys.readouterr().out


def test_unknown_profile_is_readable_error(root, capsys):
    assert run(root, "coverage", "--profile", "nie_ma") == 1
    err = capsys.readouterr().err
    assert "BŁĄD" in err and "Nie znaleziono profilu" in err


def test_data_pipeline_commands(root, tmp_path, capsys):
    scans = tmp_path / "skany"
    scans.mkdir()
    for i, lines in enumerate(PAGES[:2]):
        render_text_page(lines, seed=i).save(scans / f"strona{i}.png")
    assert run(root, "profile", "create", "Test") == 0
    assert run(root, "import", "--profile", "test", str(scans)) == 0
    assert run(root, "import", "--profile", "test", str(scans / "strona0.png")) == 0  # duplicate skipped
    assert "pominięto" in capsys.readouterr().out
    assert run(root, "prepare", "--profile", "test", "--remove-lines", "off") == 0
    assert "linie: 6" in capsys.readouterr().out
    assert run(root, "samples", "list", "--profile", "test", "--filter", "missing") == 0
    listing = capsys.readouterr().out
    ids = [line.split()[0] for line in listing.splitlines()[2:] if line.strip()]
    assert len(ids) == 6
    assert run(root, "samples", "set", ids[0], "--text", "Ala ma kota", "--approve") == 0
    assert run(root, "samples", "set", ids[1], "--text", r"\frac{1}{2}", "--type", "math") == 0
    assert run(root, "samples", "set", ids[2], "--reject") == 0
    capsys.readouterr()
    assert run(root, "samples", "list", "--profile", "test", "--filter", "math") == 0
    assert ids[1] in capsys.readouterr().out
    out = tmp_path / "export.jsonl"
    assert run(root, "samples", "export", "--profile", "test", "--out", str(out)) == 0
    records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1 and records[0]["transcription"] == "Ala ma kota" and records[0]["approved"]
    assert run(root, "coverage", "--profile", "test") == 0
    assert "Pokrycie alfabetu" in capsys.readouterr().out
    sheet = tmp_path / "arkusz.pdf"
    assert run(root, "sheet", "--profile", "test", "--out", str(sheet), "--pages", "1") == 0
    assert len(pdfium.PdfDocument(str(sheet))) == 1
    assert run(root, "glyphs", "extract", "--profile", "test") == 0
    assert run(root, "glyphs", "list", "--profile", "test") == 0


def test_generate_and_math(root, tmp_path, capsys):
    ctx = load_app_context(root)
    profile = ctx.profiles.create("Glify")
    add_profile_glyphs(ctx, profile.id)
    pdf = tmp_path / "notatka.pdf"
    assert run(root, "generate", "--profile", profile.id, "--input", str(EXAMPLE), "--out", str(pdf), "--seed", "3") == 0
    out = capsys.readouterr().out
    assert "Wygenerowano" in out and "backend: glyph" in out
    assert len(pdfium.PdfDocument(str(pdf))) >= 2
    png_dir = tmp_path / "png"
    assert run(root, "generate", "--profile", profile.id, "--text", "Ala ma kota\\n\\nDruga linia", "--out",
               str(png_dir)) == 0
    assert (png_dir / "strona_001.png").exists()
    formula = tmp_path / "wzor.png"
    assert run(root, "math", "--profile", profile.id, r"\sum_{n=1}^{\infty} \frac{1}{n^2}", "--out", str(formula)) == 0
    assert formula.exists()
    assert "Ostrzeżenia" in capsys.readouterr().out  # procedural ∑/∞ are reported
    assert run(root, "math", "--profile", profile.id, r"\frac{1}", "--out", str(formula)) == 1
    assert "argument" in capsys.readouterr().err


def test_diagnose(root, capsys):
    assert run(root, "diagnose", "--json") in (0, 1)
    checks = json.loads(capsys.readouterr().out)
    groups = {c["group"] for c in checks}
    assert groups >= {"System", "Pakiety", "Katalogi", "Baza"}
    assert "Modele" not in groups


def test_evaluate_glyph_backend(root, tmp_path, capsys):
    ctx = load_app_context(root)
    profile = prepare_profile_data(ctx, ctx.profiles.create("Ocena"), tmp_path)
    add_profile_glyphs(ctx, profile.id)
    out_dir = tmp_path / "ocena"
    assert run(root, "evaluate", "--profile", profile.id, "--out", str(out_dir), "--count", "4") == 0
    assert (out_dir / "oryginal_vs_generacja.png").exists()
    report = json.loads((out_dir / "raport.json").read_text(encoding="utf-8"))
    assert report["backend"] == "glyph" and len(report["compared_words"]) == 4


def test_removed_model_commands_are_gone(root, capsys):
    for command in ("train", "jobs", "weights"):
        with pytest.raises(SystemExit):
            run(root, command)
    capsys.readouterr()
