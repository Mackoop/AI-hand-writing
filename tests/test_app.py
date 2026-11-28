"""Streamlit UI smoke/flow tests (streamlit.testing.v1.AppTest, CPU)."""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from handwriting.core.context import load_app_context
from handwriting.core.paths import PACKAGE_DIR

from .conftest import add_profile_glyphs, prepare_profile_data

APP = str(PACKAGE_DIR / "app" / "main.py")
PAGES = ["Start", "Pisz litery", "Arkusz do druku", "Biblioteka liter", "Notatka", "Skany notatek", "Ustawienia",
         "Pomoc"]


@pytest.fixture()
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDWRITING_HOME", str(tmp_path))
    monkeypatch.delenv("HANDWRITING_CONFIG", raising=False)
    return tmp_path


def open_app() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    return at


def goto(at: AppTest, page: str) -> AppTest:
    at.sidebar.radio(key="page").set_value(page).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def choose(at: AppTest, key: str, value: str) -> AppTest:
    at.radio(key=key).set_value(value).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def errors(at: AppTest) -> list[str]:
    return [e.value for e in at.error]


def button(at: AppTest, label: str):
    matches = [b for b in at.button if b.label == label]
    assert matches, f"brak przycisku {label!r}: {[b.label for b in at.button]}"
    return matches[0]


def test_all_pages_without_profiles(root):
    at = open_app()
    for page in PAGES:
        goto(at, page)
        assert not errors(at), (page, errors(at))


@pytest.fixture()
def data_root(root, tmp_path):
    ctx = load_app_context(root)
    profile = prepare_profile_data(ctx, ctx.profiles.create("Moje pismo"), tmp_path)
    add_profile_glyphs(ctx, profile.id)
    return root, ctx, profile


def test_all_pages_with_data(data_root):
    at = open_app()
    for page in PAGES:
        goto(at, page)
        assert not errors(at), (page, errors(at))
    goto(at, "Start")
    assert any(m.label == "Znaki z glifami" for m in at.metric)
    goto(at, "Skany notatek")
    for step in ("2. Przepisz linie", "Eksport danych"):
        choose(at, "scan_step", step)
        assert not errors(at), (step, errors(at))


def test_star_requests(root):
    at = open_app()
    markdown = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "Star" in markdown and "github.com/Mackoop/AI-hand-writing" in " ".join(
        b.url for b in at.get("link_button"))
    button(at, "Gwiazdka już jest ⭐").click().run()
    assert not at.exception
    assert load_app_context(root).config.ui.star_acknowledged
    at = open_app()
    assert "Dziękuję za gwiazdkę" in " ".join(c.value for c in at.sidebar.caption)


def test_create_profile_via_ui(root):
    at = goto(open_app(), "Start")
    name_input = next(t for t in at.text_input if t.label == "Nazwa")
    name_input.input("Pismo szkolne")
    next(b for b in at.button if b.label == "Utwórz profil").click().run()
    assert not at.exception
    ctx = load_app_context(root)
    assert [p.id for p in ctx.profiles.list()] == ["pismo_szkolne"]
    assert at.sidebar.selectbox(key="_profile_select").value == "pismo_szkolne"


def test_annotation_editor_approve(data_root):
    root, ctx, profile = data_root
    sample = ctx.repo.list_samples(profile.id)[0]
    ctx.repo.update_sample(sample.id, status="pending")
    at = choose(goto(open_app(), "Skany notatek"), "scan_step", "2. Przepisz linie")
    text = at.text_input(key=f"tr_{sample.id}")
    text.input("Ala ma psa")
    button(at, "Zatwierdź i dalej ▶").click().run()
    assert not at.exception and not errors(at)
    updated = ctx.repo.get_sample(sample.id)
    assert updated.status == "approved" and updated.transcription == "Ala ma psa"


def test_quick_review_approves_lines_with_words(data_root):
    root, ctx, profile = data_root
    samples = ctx.repo.list_samples(profile.id)[:2]
    for sample in samples:
        ctx.repo.update_sample(sample.id, status="pending")
        for word in ctx.repo.list_words_for_sample(sample.id):
            ctx.repo.update_word(word.id, status="uncertain")
    at = choose(goto(open_app(), "Skany notatek"), "scan_step", "2. Przepisz linie")
    assert any(b.label.startswith("✅ Zatwierdź zaznaczone (2)") for b in at.button), [b.label for b in at.button]
    button(at, "✅ Zatwierdź zaznaczone (2)").click().run()
    assert not at.exception and not errors(at)
    for sample in samples:
        assert ctx.repo.get_sample(sample.id).status == "approved"
        assert {w.status for w in ctx.repo.list_words_for_sample(sample.id)} == {"approved"}


def test_generator_generate_regenerate(data_root):
    at = goto(open_app(), "Notatka")
    at.text_area(key="gen_source").input("# Tytuł\n\nAla ma kota i $x^2$.\n\nDruga linia tekstu.").run()
    button(at, "✍️ Generuj").click().run()
    assert not at.exception and not errors(at), errors(at)
    assert any("stron: 1" in s.value for s in at.success)
    button(at, "🔄 Regeneruj linię").click().run()
    assert not at.exception and not errors(at)
    button(at, "🔄 Regeneruj stronę").click().run()
    assert not at.exception and not errors(at)
    exports = at.session_state["_gen_exports"]
    assert exports["pdf"].startswith(b"%PDF")  # the "Eksportuj PDF" download payload


def test_generator_variation_effects_have_their_own_switches(data_root):
    at = goto(open_app(), "Notatka")
    at.checkbox(key="var_slant_on").uncheck().run()
    assert not at.exception and not errors(at), errors(at)
    variation = at.session_state["gen_config"]["variation"]
    assert variation["slant_on"] is False and variation["slant_jitter_deg"] > 0  # strength kept for later
    assert at.slider(key="var_slant_jitter_deg").disabled
    assert not at.slider(key="var_size_jitter").disabled
    at.toggle(key="var_enabled").set_value(False).run()
    assert at.checkbox(key="var_size_on").disabled and at.slider(key="var_size_jitter").disabled
    button(at, "✍️ Generuj").click().run()
    assert not at.exception and not errors(at), errors(at)


def test_glyph_variant_can_be_relabelled_in_the_panel(data_root):
    root, ctx, profile = data_root
    glyph = ctx.repo.list_glyphs(profile.id, char="a")[0]
    at = goto(open_app(), "Biblioteka liter")
    at.selectbox(key="ann_glyph_char").set_value("a").run()
    at.button(key=f"ann_g_edit_{glyph.id}").click().run()
    assert not at.exception and not errors(at), errors(at)
    at.text_input(key=f"ann_g_{glyph.id}_char").input("o")
    at.button(key=f"ann_g_{glyph.id}_save").click().run()
    assert not at.exception and not errors(at), errors(at)
    assert ctx.repo.get_glyph(glyph.id).char == "o"


def test_glyph_studio_queue_shows_missing_character(data_root):
    at = goto(open_app(), "Pisz litery")
    markdown = " ".join(m.value for m in at.markdown)
    assert "glyph-target" in markdown  # the queue picked a character to draw
    assert any(m.label == "Warianty w użyciu" for m in at.metric)


def test_math_page_errors_are_readable(data_root):
    at = choose(goto(open_app(), "Notatka"), "note_mode", "Pojedynczy wzór")
    assert not errors(at)
    at.text_input(key="math_src").input(r"\frac{1}").run()
    assert any("argument" in e for e in errors(at))


def test_math_page_shares_variation_switches_with_generator(data_root):
    at = choose(goto(open_app(), "Notatka"), "note_mode", "Pojedynczy wzór")
    assert at.checkbox(key="var_warp_on").value is False  # letter warp is off by default
    at.checkbox(key="var_warp_on").check().run()
    assert not at.exception and not errors(at), errors(at)
    assert at.session_state["gen_config"]["variation"]["warp_on"] is True
    assert at.image  # the formula is rendered with the changed settings
    choose(at, "note_mode", "Notatka")
    assert at.checkbox(key="var_warp_on").value is True


def test_settings_save(root):
    at = goto(open_app(), "Ustawienia")
    button(at, "Zapisz ustawienia rozpoznawania").click().run()
    assert not at.exception and not errors(at)
    assert (root / "configs" / "local.yaml").exists()
