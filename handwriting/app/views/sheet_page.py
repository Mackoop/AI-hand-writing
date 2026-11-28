"""Printable worksheet: download, fill in by hand, scan, upload → letters in the library."""

from __future__ import annotations

import streamlit as st

from handwriting.app.common import guard, require_profile
from handwriting.app.views import import_notes
from handwriting.app.views.annotate import sheet_form
from handwriting.core.context import AppContext


def _upload(ctx: AppContext, profile) -> None:
    from handwriting.data.pipeline import DataPreparation

    files = st.file_uploader("Skan lub zdjęcie wypełnionego arkusza (PDF, PNG, JPG)", type=["pdf", "png", "jpg", "jpeg"],
                             accept_multiple_files=True, key="sheet_files")
    if st.button("Wgraj i odczytaj arkusz", type="primary", disabled=not files):
        with guard():
            prep = DataPreparation(ctx)
            pre, seg = import_notes.default_settings(ctx)
            new_pages: list[str] = []
            for f in files or []:
                result = prep.import_upload(profile.id, f.name, f.getvalue())
                if result.skipped:
                    st.warning(f"{f.name}: {result.message}")
                new_pages.extend(p.id for p in result.pages)
            import_notes.process_new(ctx, prep, new_pages, "template_sheet", pre, seg)


def render(ctx: AppContext) -> None:
    st.title("Arkusz do druku")
    profile = require_profile(ctx)
    if profile is None:
        return
    st.markdown("Cały alfabet bez tabletu:\n"
                "1. **Pobierz arkusz** (PDF) i wydrukuj w skali 100 %.\n"
                "2. **Wypełnij** ciemnym długopisem — każdy znak w osobnej ramce, na linii bazowej.\n"
                "3. **Zeskanuj albo sfotografuj** z góry (widoczne 4 czarne kwadraty) i **wgraj** poniżej. "
                "Litery trafią do biblioteki same.")
    st.subheader("1. Pobierz arkusz")
    sheet_form(ctx, profile)
    st.subheader("3. Wgraj wypełniony arkusz")
    _upload(ctx, profile)
