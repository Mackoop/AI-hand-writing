"""Notatka screen: note text → handwritten pages; regenerate page/line; PNG/PDF export; single formulas."""

from __future__ import annotations

import time

import streamlit as st

from handwriting.app import star
from handwriting.app.common import get_service, guard, require_profile
from handwriting.core.config import GenerationConfig, GlyphRenderSettings, VariationSettings, validate_config
from handwriting.core.context import AppContext
from handwriting.core.paths import PACKAGE_DIR

GEN_KEY = "generated"
CONFIG_KEY = "gen_config"  # settings shared by the note and the single-formula mode
MODES = ["Notatka", "Pojedynczy wzór"]
PAPERS = {"white": "gładki", "lined": "w linie", "grid": "w kratkę"}


def _example_text(ctx: AppContext) -> str:
    for path in (ctx.workspace.root / "examples" / "notatka.md", PACKAGE_DIR.parent / "examples" / "notatka.md"):
        if path.exists():
            return path.read_text(encoding="utf-8")
    return "# Notatka\n\nTreść notatki z wzorem $a^2 + b^2 = c^2$.\n"


def _quick_settings(page: dict) -> None:
    """The settings most people change: paper, handwriting size, ink colour, footer."""
    c1, c2, c3 = st.columns(3)
    page["paper"] = c1.radio("Papier", list(PAPERS), horizontal=True, index=list(PAPERS).index(page["paper"]),
                             format_func=PAPERS.get)
    page["x_height_mm"] = c2.slider("Wielkość pisma [mm]", 1.0, 10.0, float(min(10.0, max(1.0, page["x_height_mm"]))),
                                    0.1, help="Wysokość małej litery x. Odstęp linii zmienisz w „Strona i marginesy”.")
    page["ink_color"] = c3.color_picker("Kolor tuszu", page["ink_color"])
    page["star_footer"] = st.checkbox(
        "Stopka „Wygenerowano w AI-hand-writing ★” na dole strony", page.get("star_footer", True),
        help="Mała szara linijka z adresem projektu i prośbą o gwiazdkę na GitHubie. Pomaga innym znaleźć projekt.")


def _page_settings(page: dict) -> None:
    c1, c2, c3 = st.columns(3)
    with c1:
        page["size"] = st.selectbox("Format", ["A4", "A5", "custom"], index=["A4", "A5", "custom"].index(page["size"]),
                                    format_func=lambda f: "własny" if f == "custom" else f)
        if page["size"] == "custom":
            page["width_mm"] = st.number_input("Szerokość [mm]", 30.0, 2000.0, float(page["width_mm"]))
            page["height_mm"] = st.number_input("Wysokość [mm]", 30.0, 2000.0, float(page["height_mm"]))
        page["orientation"] = st.radio("Orientacja", ["portrait", "landscape"], horizontal=True,
                                       index=["portrait", "landscape"].index(page["orientation"]),
                                       format_func=lambda o: {"portrait": "pionowa", "landscape": "pozioma"}[o])
        page["dpi"] = st.select_slider("Rozdzielczość [dpi]", [100, 150, 200, 250, 300], value=page["dpi"]
                                       if page["dpi"] in (100, 150, 200, 250, 300) else 200,
                                       help="200 dpi wystarcza do druku i na tablet; 300 dpi = większe pliki.")
    with c2:
        page["margin_top_mm"] = st.number_input("Margines górny [mm]", 0.0, 100.0, float(page["margin_top_mm"]))
        page["margin_bottom_mm"] = st.number_input("Margines dolny [mm]", 0.0, 100.0, float(page["margin_bottom_mm"]))
        page["margin_left_mm"] = st.number_input("Margines lewy [mm]", 0.0, 100.0, float(page["margin_left_mm"]))
        page["margin_right_mm"] = st.number_input("Margines prawy [mm]", 0.0, 100.0, float(page["margin_right_mm"]))
        width = st.number_input("Maks. szerokość tekstu [mm] (0 = do marginesu)", 0.0, 1000.0,
                                float(page["max_text_width_mm"] or 0.0))
        page["max_text_width_mm"] = width if width > 10 else None
    with c3:
        page["line_height_mm"] = st.number_input("Odstęp linii [mm]", 2.0, 100.0, float(page["line_height_mm"]), 0.5)
        page["line_spacing"] = st.number_input("Interlinia (mnożnik)", 0.5, 4.0, float(page["line_spacing"]), 0.1)
        page["margin_line"] = st.checkbox("Linia marginesu", page["margin_line"])
        page["paper_color"] = st.color_picker("Kolor papieru", page["paper_color"])
        page["line_color"] = st.color_picker("Kolor linii/kratki", page["line_color"])


# (switch, amount, label, min, max, step, section holding the amount)
LETTER_EFFECTS = [
    ("slant_on", "slant_jitter_deg", "Pochylenie liter [°]", 0.0, 8.0, 0.1, "variation"),
    ("size_on", "size_jitter", "Wielkość liter", 0.0, 0.2, 0.01, "variation"),
    ("letter_spacing_on", "letter_spacing_jitter", "Odstępy między literami", 0.0, 0.5, 0.01, "variation"),
    ("vertical_on", "vertical_jitter", "Drgania pionowe liter", 0.0, 0.15, 0.005, "variation"),
    ("warp_on", "elastic_warp", "Odkształcenie kształtu liter", 0.0, 0.1, 0.005, "glyph"),
]
LINE_EFFECTS = [
    ("word_spacing_on", "word_spacing_jitter", "Odstępy między słowami", 0.0, 0.6, 0.01, "variation"),
    ("baseline_drift_on", "baseline_drift_mm", "Falowanie linii bazowej [mm]", 0.0, 3.0, 0.1, "variation"),
    ("line_angle_on", "line_angle_deg", "Pochylenie wierszy [°]", 0.0, 3.0, 0.05, "variation"),
    ("line_end_raggedness_on", "line_end_raggedness_mm", "Nierówne końce wierszy [mm]", 0.0, 30.0, 0.5, "variation"),
]


def _effect(var: dict, glyph: dict, switch: str, amount: str, label: str, lo: float, hi: float, step: float,
            section: str) -> None:
    """One variation effect: its own switch plus its strength."""
    target = glyph if section == "glyph" else var
    var[switch] = st.checkbox(label, var[switch], disabled=not var["enabled"], key=f"var_{switch}")
    target[amount] = st.slider(label, lo, hi, float(target[amount]), step, key=f"var_{amount}",
                               format="%.3f" if step < 0.01 else None,
                               disabled=not (var["enabled"] and var[switch]), label_visibility="collapsed")


def variation_settings(var: dict, glyph: dict, line_effects: bool = True) -> None:
    """The "Zmienność pisma i glify" controls (shared by the Generator and Mathematics screens)."""
    for key, value in VariationSettings().model_dump().items():  # settings saved by an older version
        var.setdefault(key, value)
    for key, value in GlyphRenderSettings().model_dump().items():
        glyph.setdefault(key, value)
    var["enabled"] = st.toggle("Naturalna zmienność pisma", var["enabled"], key="var_enabled",
                               help="Wyłącza wszystkie efekty naraz. Każdy efekt ma też własny przełącznik.")
    st.caption("Włączaj efekty pojedynczo i porównuj wynik: przy tym samym seedzie przełączenie efektu zmienia "
               "tylko ten efekt — litery i pozostałe efekty zostają takie same.")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Litery**")
        for effect in LETTER_EFFECTS:
            _effect(var, glyph, *effect)
    with c2:
        if line_effects:
            st.markdown("**Słowa i wiersze**")
            for effect in LINE_EFFECTS:
                _effect(var, glyph, *effect)
        else:
            st.caption("Efekty słów i wierszy (odstępy między słowami, falowanie i pochylenie wierszy) działają "
                       "na wzory w notatce — ustawisz je w trybie „Notatka”.")
    st.markdown("**Składanie liter**")
    c3, c4 = st.columns(2)
    policies = ["font", "placeholder", "skip", "error"]
    glyph["missing_glyph_policy"] = c3.selectbox(
        "Brakujący znak", policies, index=policies.index(glyph["missing_glyph_policy"]),
        format_func=lambda p: {"font": "czcionka zastępcza (z ostrzeżeniem)", "placeholder": "ramka □ (z ostrzeżeniem)",
                               "skip": "pomiń (z ostrzeżeniem)", "error": "przerwij z błędem"}[p])
    glyph["compose_diacritics"] = c3.checkbox("Składaj ą, ę, ł… z litery bazowej i znaku diakrytycznego (z ostrzeżeniem)",
                                              glyph["compose_diacritics"])
    glyph["letter_spacing"] = c4.slider("Odstęp między literami", -0.2, 0.8, float(glyph["letter_spacing"]), 0.01)
    glyph["word_spacing"] = c4.slider("Odstęp między słowami", 0.3, 2.0, float(glyph["word_spacing"]), 0.05)
    glyph["harmonize"] = c3.checkbox("Ujednolić bibliotekę (linia bazowa, skala, grubość, pomijanie odstających wariantów)",
                                     glyph["harmonize"])
    glyph["stroke_normalization"] = c3.slider("Ujednolicenie grubości kreski", 0.0, 1.0,
                                              float(glyph["stroke_normalization"]), 0.05, disabled=not glyph["harmonize"])
    glyph["ink_texture"] = c4.slider("Nierównomierność tuszu", 0.0, 0.3, float(glyph["ink_texture"]), 0.01)


def load_settings(ctx: AppContext) -> dict:
    """Generation settings as editable data (shared by the note and the single-formula mode)."""
    from handwriting.generation.service import default_generation_config

    base = st.session_state.get(CONFIG_KEY) or default_generation_config(ctx).model_dump(mode="json")
    return {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}


def save_settings(data: dict) -> GenerationConfig:
    config = validate_config(GenerationConfig, data, source="ustawienia generatora")
    st.session_state[CONFIG_KEY] = config.model_dump(mode="json")
    return config


def _settings(ctx: AppContext) -> GenerationConfig:
    data = load_settings(ctx)
    _quick_settings(data["page"])
    with st.expander("Strona i marginesy"):
        _page_settings(data["page"])
    with st.expander("Naturalność pisma"):
        variation_settings(data["variation"], data["glyph"])
    with st.expander("Więcej opcji"):
        data["seed"] = int(st.number_input("Seed (ten sam seed = ten sam wynik)", 0, 2**31 - 1,
                                           int(data.get("seed", 1234)),
                                           help="Zmień, żeby dostać inne warianty liter dla tego samego tekstu."))
    return save_settings(data)


def _generate(ctx: AppContext, profile, source: str, config: GenerationConfig) -> None:
    service = get_service()
    bar = st.progress(0.0, text="Przygotowanie liter…")
    started = time.time()

    def progress(fraction: float, message: str) -> None:
        bar.progress(min(1.0, max(0.0, fraction)), text=message)

    doc, composer = service.compose(profile.id, source, config, progress)
    images = service.render_all(doc, composer)
    bar.empty()
    st.session_state[GEN_KEY] = {"doc": doc, "composer": composer, "images": images, "dpi": config.page.dpi,
                                 "profile": profile.id, "seconds": time.time() - started, "version": 0}


def _downloads(ctx: AppContext, gen: dict, page_index: int) -> None:
    from handwriting.export.pdf import pdf_bytes
    from handwriting.export.png import page_png_bytes, pages_zip_bytes

    doc, images, dpi = gen["doc"], gen["images"], gen["dpi"]
    stem = f"notatka_{gen['profile']}"
    cache = st.session_state.setdefault("_gen_exports", {})
    key = (id(doc), gen["version"])
    if cache.get("key") != key:
        cache.clear()
        cache["key"] = key
    if "pdf" not in cache:
        cache["pdf"] = pdf_bytes(images, dpi, title="Notatki")
    d1, d2, d3, d4 = st.columns(4)
    d1.download_button("⬇️ Pobierz PDF", cache["pdf"], file_name=f"{stem}.pdf", mime="application/pdf",
                       type="primary", width="stretch")
    d2.download_button("PNG (ta strona)", page_png_bytes(images[page_index], dpi),
                       file_name=f"{stem}_strona_{page_index + 1:03d}.png", mime="image/png", width="stretch")
    if len(images) > 1:
        if "zip" not in cache:
            cache["zip"] = pages_zip_bytes(images, dpi, stem="strona")
        d3.download_button("PNG (wszystkie, ZIP)", cache["zip"], file_name=f"{stem}_png.zip",
                           mime="application/zip", width="stretch")
    if d4.button("Zapisz w folderze wyników", width="stretch"):
        with guard():
            service = get_service()
            out = service.output_dir(gen["profile"]) / f"notatka_{time.strftime('%Y%m%d_%H%M%S')}.pdf"
            paths = service.export(images, dpi, out)
            st.success(f"Zapisano: {paths[0]}")
    star.inline_request(ctx)


def _preview(ctx: AppContext) -> None:
    gen = st.session_state[GEN_KEY]
    doc, composer, images = gen["doc"], gen["composer"], gen["images"]
    st.success(f"Gotowe — stron: {len(images)} • czas: {gen['seconds']:.1f} s")
    page_index = 0
    if len(images) > 1:
        page_index = st.select_slider("Strona", list(range(len(images))), format_func=lambda i: f"{i + 1}",
                                      key=f"gen_page_{id(doc)}") or 0
    page_index = min(page_index, len(images) - 1)
    _downloads(ctx, gen, page_index)
    warnings = doc.all_warnings()
    if warnings:
        with st.expander(f"⚠️ Ostrzeżenia ({len(warnings)}) — brakujące/zastąpione znaki, uproszczenia wzorów"):
            for w in warnings[:200]:
                st.markdown(f"- {w}")
    lines = doc.pages[page_index].lines
    c1, c2, c3 = st.columns([1, 2, 1])
    if c1.button("🔄 Regeneruj stronę"):
        with guard(), st.spinner("Regeneruję stronę…"):
            composer.regenerate_page(doc, page_index)
            images[page_index] = composer.render_page(doc, page_index)
            gen["version"] += 1
            st.rerun()
    if lines:
        line_index = c2.selectbox("Linia", list(range(len(lines))), key=f"gen_line_{page_index}",
                                  format_func=lambda i: f"{i + 1}: {lines[i].text()[:70] or '(' + lines[i].kind + ')'}",
                                  label_visibility="collapsed")
        if c3.button("🔄 Regeneruj linię"):
            with guard(), st.spinner("Regeneruję linię…"):
                composer.regenerate_line(doc, page_index, int(line_index))
                images[page_index] = composer.render_page(doc, page_index)
                gen["version"] += 1
                st.rerun()
    st.image(images[page_index], width="stretch")


def render(ctx: AppContext) -> None:
    st.title("Notatka")
    profile = require_profile(ctx)
    if profile is None:
        return
    mode = st.radio("Tryb", MODES, horizontal=True, key="note_mode", label_visibility="collapsed")
    if mode == MODES[1]:
        from handwriting.app.views.math_page import render_body

        render_body(ctx, profile)
        return
    left, right = st.columns([1, 1])
    with left:
        if "gen_source" not in st.session_state:
            st.session_state["gen_source"] = _example_text(ctx)
        upload = st.file_uploader("Wczytaj plik tekstowy (.md, .txt)", type=["md", "txt"], key="gen_upload")
        if upload is not None and st.button("Wstaw treść pliku"):
            st.session_state["gen_source"] = upload.getvalue().decode("utf-8", errors="replace")
            st.rerun()
        source = st.text_area("Treść notatki", height=420, key="gen_source")
        st.caption("Nagłówki `#`, listy `-`, wzory `$…$` i `$$…$$`, nowa strona `\\newpage`. "
                   "Pełna składnia: ekran „Pomoc”.")
    with right:
        config = None
        with guard():
            config = _settings(ctx)
    if config is None:
        return
    if st.button("✍️ Generuj", type="primary"):
        with guard():
            _generate(ctx, profile, source, config)
    gen = st.session_state.get(GEN_KEY)
    if gen and gen.get("profile") == profile.id:
        _preview(ctx)
