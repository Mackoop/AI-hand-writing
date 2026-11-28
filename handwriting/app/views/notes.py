"""Scans of handwritten notes (advanced): import, transcribe lines, cut letters out of them."""

from __future__ import annotations

import streamlit as st

from handwriting.app.common import require_profile
from handwriting.app.views import import_notes
from handwriting.app.views.annotate import export_data, line_editor, quick_review
from handwriting.core.context import AppContext

STEPS = ["1. Wgraj skany", "2. Przepisz linie", "Eksport danych"]


def render(ctx: AppContext) -> None:
    st.title("Skany notatek")
    st.caption("Dla zaawansowanych. Zamiast pisać litery od nowa, wytnij je z własnych zeszytów: wgraj skany, "
               "przepisz tekst linii (ręcznie albo przez Claude) i zatwierdź je, a potem w „Biblioteka liter” "
               "kliknij „Wytnij znaki z zatwierdzonych linii”. Działa najlepiej dla liter drukowanych.")
    profile = require_profile(ctx)
    if profile is None:
        return
    step = st.radio("Krok", STEPS, horizontal=True, key="scan_step", label_visibility="collapsed")
    if step == STEPS[0]:
        import_notes.render_body(ctx, profile)
    elif step == STEPS[1]:
        tab_quick, tab_editor = st.tabs(["Szybkie zatwierdzanie", "Edytor linii"])
        with tab_quick:
            quick_review(ctx, profile)
        with tab_editor:
            line_editor(ctx, profile)
    else:
        export_data(ctx, profile)
