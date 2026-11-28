"""Import of scans/photos: upload or local folder, preprocessing and line segmentation."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from handwriting.app.common import guard
from handwriting.core.config import DataConfig, PreprocessSettings, SegmentationSettings, load_config
from handwriting.core.context import AppContext
from handwriting.data.repository import SampleFilter
from handwriting.utils.images import load_gray

STATUS_LABELS = {"imported": "zaimportowana", "segmented": "podzielona na linie", "sheet_read": "arkusz odczytany",
                 "failed": "błąd", "processed": "przetworzona"}


def _defaults(ctx: AppContext) -> DataConfig | None:
    path = ctx.workspace.configs_dir / "data.yaml"
    if not path.exists():
        return None
    try:
        return load_config(DataConfig, path)
    except Exception:  # noqa: BLE001 - UI falls back to built-in defaults
        return None


def _settings_form(ctx: AppContext) -> tuple[str, PreprocessSettings, SegmentationSettings]:
    defaults = _defaults(ctx)
    pre = defaults.preprocessing.model_copy() if defaults else PreprocessSettings()
    seg = defaults.segmentation.model_copy() if defaults else SegmentationSettings()
    with st.expander("Ustawienia przetwarzania", expanded=False):
        kind = st.radio("Rodzaj stron", ["auto", "notes", "template_sheet"], horizontal=True,
                        format_func=lambda k: {"auto": "wykryj automatycznie", "notes": "notatki",
                                               "template_sheet": "arkusz pisma"}[k])
        c1, c2, c3 = st.columns(3)
        with c1:
            pre.auto_orient = st.checkbox("Automatyczna orientacja (EXIF, obrót 90°)", pre.auto_orient)
            pre.rotation = st.selectbox("Dodatkowy obrót", [0, 90, 180, 270], index=[0, 90, 180, 270].index(pre.rotation))
            pre.deskew = st.checkbox("Prostowanie pochylenia", pre.deskew)
            pre.perspective = st.radio("Korekta perspektywy (zdjęcia)", ["auto", "off"],
                                       index=["auto", "off"].index(pre.perspective), horizontal=True)
        with c2:
            pre.normalize_contrast = st.checkbox("Wyrównanie kontrastu i oświetlenia", pre.normalize_contrast)
            pre.denoise = st.checkbox("Odszumianie", pre.denoise)
            pre.denoise_strength = st.slider("Siła odszumiania", 0, 30, pre.denoise_strength)
            pre.detect_text_area = st.checkbox("Wykrywanie obszaru tekstu", pre.detect_text_area)
        with c3:
            pre.remove_ruled_lines = st.checkbox(
                "Usuń linie zeszytu", pre.remove_ruled_lines,
                help="Usuwa długie, cienkie linie papieru. Kreski ułamkowe, minusy, podkreślenia i elementy liter "
                     "są chronione; oryginalny skan zawsze zostaje zachowany.")
            pre.ruled_line_mode = st.radio("Rodzaj papieru", ["horizontal", "grid"], horizontal=True,
                                           index=["horizontal", "grid"].index(pre.ruled_line_mode),
                                           format_func=lambda m: {"horizontal": "w linie", "grid": "w kratkę"}[m])
            seg.split_words = st.checkbox("Dziel linie na słowa", seg.split_words)
            seg.word_gap_factor = st.slider("Próg przerwy między słowami", 0.1, 1.5, float(seg.word_gap_factor), 0.05)
    return kind, pre, seg


def default_settings(ctx: AppContext) -> tuple[PreprocessSettings, SegmentationSettings]:
    """Processing settings from configs/data.yaml (no widgets)."""
    defaults = _defaults(ctx)
    pre = defaults.preprocessing.model_copy() if defaults else PreprocessSettings()
    seg = defaults.segmentation.model_copy() if defaults else SegmentationSettings()
    return pre, seg


def process_new(ctx: AppContext, prep, page_ids: list[str], kind: str, pre, seg) -> None:
    if not page_ids:
        return
    bar = st.progress(0.0, text="Przetwarzanie stron…")
    errors = 0
    lines = glyphs = 0
    for i, page_id in enumerate(page_ids):
        report = prep.process_page(page_id, pre, seg, kind)
        lines += report.lines
        glyphs += report.glyphs
        if report.error:
            errors += 1
            st.error(f"Strona {page_id}: {report.error}")
        bar.progress((i + 1) / len(page_ids), text=f"Strona {i + 1}/{len(page_ids)}")
    bar.empty()
    if kind == "template_sheet":
        st.success(f"Odczytano {len(page_ids) - errors} z {len(page_ids)} stron arkusza: nowych liter {glyphs}. "
                   "Zobacz je na ekranie „Biblioteka liter”.")
        return
    st.success(f"Przetworzono {len(page_ids)} stron: linii {lines}, liter z arkuszy {glyphs}, błędów {errors}. "
               "Teraz w kroku „2. Przepisz linie” rozpoznaj tekst linii (Claude) albo przepisz go i zatwierdź linie.")


def _import_section(ctx: AppContext, profile, kind, pre, seg) -> None:
    from handwriting.data.pipeline import DataPreparation

    prep = DataPreparation(ctx)
    tab_upload, tab_folder = st.tabs(["Wgraj pliki", "Folder na dysku"])
    with tab_upload:
        files = st.file_uploader("Skany lub zdjęcia notatek (PDF, PNG, JPG)", type=["pdf", "png", "jpg", "jpeg"],
                                 accept_multiple_files=True)
        if st.button("Importuj i przetwórz", type="primary", disabled=not files):
            with guard():
                new_pages: list[str] = []
                for f in files or []:
                    result = prep.import_upload(profile.id, f.name, f.getvalue())
                    if result.skipped:
                        st.warning(f"{f.name}: {result.message}")
                    new_pages.extend(p.id for p in result.pages)
                process_new(ctx, prep, new_pages, kind, pre, seg)
    with tab_folder:
        folder = st.text_input("Ścieżka do pliku lub folderu (przeszukiwany rekurencyjnie)",
                               placeholder=r"np. D:\Skany\notatki")
        if st.button("Importuj z dysku", disabled=not folder):
            with guard():
                results = prep.import_paths(profile.id, [Path(folder)])
                for r in results:
                    if r.skipped:
                        st.warning(f"{r.path.name}: {r.message}")
                process_new(ctx, prep, [p.id for r in results for p in r.pages], kind, pre, seg)
    st.caption("Oryginalne pliki są kopiowane do folderu profilu i nigdy nie są modyfikowane ani usuwane przez przetwarzanie.")


def _pages_section(ctx: AppContext, profile, kind, pre, seg) -> None:
    from handwriting.data.pipeline import DataPreparation

    pages = ctx.repo.list_pages(profile.id)
    st.subheader(f"Strony ({len(pages)})")
    if not pages:
        st.info("Brak zaimportowanych stron.")
        return
    counts = {p.id: len(ctx.repo.list_samples(profile.id, SampleFilter(page_id=p.id))) for p in pages}
    rows = [{"strona": p.id, "rodzaj": p.kind, "status": STATUS_LABELS.get(p.status, p.status), "linie": counts[p.id],
             "błąd": p.error or ""} for p in pages]
    st.dataframe(rows, hide_index=True)
    page_id = st.selectbox("Podgląd strony", [p.id for p in pages])
    page = next(p for p in pages if p.id == page_id)
    c1, c2 = st.columns(2)
    with guard():
        c1.image(load_gray(ctx.workspace.abs(page.raw_image_path)), caption="Oryginał", width="stretch")
    if page.processed_path:
        with guard():
            c2.image(load_gray(ctx.workspace.abs(page.processed_path)), caption="Po przetworzeniu", width="stretch")
    if page.preprocess:
        with st.expander("Kroki preprocessingu"):
            st.json(page.preprocess)
    has_samples = counts[page.id] > 0
    confirm = True
    if has_samples:
        confirm = st.checkbox("Rozumiem, że ponowne przetworzenie usunie linie tej strony razem z transkrypcjami")
    if st.button("Przetwórz stronę ponownie", disabled=not confirm):
        with guard():
            report = DataPreparation(ctx).process_page(page.id, pre, seg, kind, replace_existing=True)
            if report.error:
                st.error(report.error)
            else:
                st.success(f"Linie: {report.lines}, glify: {report.glyphs}")


def render_body(ctx: AppContext, profile) -> None:
    """Upload and processing of note scans (step 1 of the "Skany notatek" screen)."""
    st.markdown("Wgraj skany lub zdjęcia własnych notatek. Strony są prostowane, czyszczone i dzielone na linie; "
                "oryginały zostają bez zmian. Wypełniony arkusz też tu zadziała (rozpoznawany po znacznikach w rogach).")
    kind, pre, seg = _settings_form(ctx)
    _import_section(ctx, profile, kind, pre, seg)
    st.divider()
    _pages_section(ctx, profile, kind, pre, seg)
