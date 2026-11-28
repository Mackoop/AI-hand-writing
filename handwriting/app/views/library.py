"""Letter library: glyph variants of every character and alphabet coverage."""

from __future__ import annotations

import streamlit as st

from handwriting.app.common import require_profile
from handwriting.app.views.annotate import coverage_report, glyph_list
from handwriting.core.context import AppContext


def render(ctx: AppContext) -> None:
    st.title("Biblioteka liter")
    st.caption("Wszystkie Twoje litery (glify). Znak może mieć kilka wariantów — notatka je miesza, więc pismo nie "
               "wygląda jak czcionka. Brakuje znaków? Dopisz je na ekranie „Pisz litery”.")
    profile = require_profile(ctx)
    if profile is None:
        return
    tab_letters, tab_coverage = st.tabs(["Litery", "Pokrycie alfabetu"])
    with tab_letters:
        glyph_list(ctx, profile)
    with tab_coverage:
        coverage_report(ctx, profile)
