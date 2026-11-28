"""Streamlit entry point: ``python -m handwriting.cli app``.

(Directly: ``streamlit run handwriting/app/main.py``.) The app runs locally;
nothing is sent to external services (the only exception is the optional,
off-by-default line recognition by Claude on the "Skany notatek" screen).
"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):  # started by `streamlit run <file>`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import streamlit as st

from handwriting.app import star
from handwriting.app.common import PROFILE_KEY, get_context, show_error
from handwriting.app.views import generator, glyph_studio, help_page, library, notes, settings, sheet_page, start
from handwriting.project import PROJECT_NAME

# screen name → (icon, render function); the order is the order of the usual workflow
PAGES = {
    "Start": ("🏠", start.render),
    "Pisz litery": ("✏️", glyph_studio.render),
    "Arkusz do druku": ("🖨️", sheet_page.render),
    "Biblioteka liter": ("🔤", library.render),
    "Notatka": ("📝", generator.render),
    "Skany notatek": ("🗂️", notes.render),
    "Ustawienia": ("⚙️", settings.render),
    "Pomoc": ("❓", help_page.render),
}
PAGE_KEY = "page"


def sidebar(ctx) -> str:
    pending_page = st.session_state.pop("_pending_page", None)
    if pending_page in PAGES:
        st.session_state[PAGE_KEY] = pending_page
    pending_profile = st.session_state.pop("_pending_profile", None)
    if pending_profile is not None:
        st.session_state["_profile_select"] = pending_profile

    with st.sidebar:
        st.markdown(f"## ✍️ {PROJECT_NAME}")
        profiles_list = ctx.profiles.list()
        ids = [p.id for p in profiles_list]
        names = {p.id: p.name for p in profiles_list}
        if ids:
            if st.session_state.get("_profile_select") not in ids:
                last = ctx.config.ui.last_profile
                st.session_state["_profile_select"] = st.session_state.get(PROFILE_KEY) if \
                    st.session_state.get(PROFILE_KEY) in ids else (last if last in ids else ids[0])
            chosen = st.selectbox("Profil pisma", ids, format_func=lambda i: names.get(i, i), key="_profile_select")
            st.session_state[PROFILE_KEY] = chosen
        else:
            st.session_state[PROFILE_KEY] = None
            st.info("Utwórz profil pisma na ekranie „Start”.")
        page = st.radio("Menu", list(PAGES), key=PAGE_KEY, label_visibility="collapsed",
                        format_func=lambda name: f"{PAGES[name][0]}  {name}")
        st.divider()
        star.sidebar_card(ctx)
        if ctx.config.transcription.enabled:
            st.caption("Dane zostają na tym komputerze — poza obrazami linii, które sam(a) wyślesz do rozpoznania "
                       "przez Claude.")
        else:
            st.caption("Dane zostają na tym komputerze.")
    return page


def main() -> None:
    st.set_page_config(page_title=PROJECT_NAME, page_icon="✍️", layout="wide")
    try:
        ctx = get_context()
    except Exception as exc:  # noqa: BLE001 - configuration/database problems
        st.title(PROJECT_NAME)
        show_error(exc)
        st.info("Uruchom diagnostykę: python -m handwriting.cli diagnose")
        return
    page = sidebar(ctx)
    star.startup_prompt(ctx)
    try:
        PAGES[page][1](ctx)
    except Exception as exc:  # noqa: BLE001 - keep the app usable after unexpected errors
        show_error(exc)


main()
