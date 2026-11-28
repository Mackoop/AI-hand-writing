"""Start screen: what the app does, the first profile and three steps with progress."""

from __future__ import annotations

import streamlit as st

from handwriting.app.common import create_profile_form, current_profile, go_to
from handwriting.app.views.glyph_studio import DEFAULT_CATEGORIES, library_status
from handwriting.core.context import AppContext
from handwriting.data.glyph_capture import glyph_needs
from handwriting.project import PROJECT_NAME


def _step(number: int, title: str, done: bool, text: str) -> None:
    st.markdown(f"#### {'✅' if done else f'{number}.'} {title}")
    st.caption(text)


def render(ctx: AppContext) -> None:
    st.title(f"✍️ {PROJECT_NAME}")
    st.markdown("Notatki **Twoim pismem odręcznym**. Raz zbierasz swoje litery, a potem każdy tekst i wzór LaTeX "
                "zamieniasz w odręczne strony do pobrania jako PNG lub PDF. Wszystko działa na tym komputerze.")
    profile = current_profile(ctx)
    if profile is None:
        st.subheader("Zacznij od profilu pisma")
        st.caption("Profil to zestaw Twoich liter. Możesz mieć kilka (np. „staranne” i „szybkie”) — nie mieszają się.")
        create_profile_form(ctx)
        return

    status = library_status(ctx, profile.id)
    needs = glyph_needs(status.usable, DEFAULT_CATEGORIES)
    missing = [n for n in needs if n.usable == 0]
    variants = sum(status.usable.values())
    m = st.columns(3)
    m[0].metric("Znaki z glifami", len(status.usable))
    m[1].metric("Brakujące znaki", len(missing), help="Litery, cyfry i interpunkcja bez żadnego wariantu.")
    m[2].metric("Warto dopisać warianty", len(needs) - len(missing),
                help="Znaki, które mają mniej wariantów niż zalecane (zwykle 2–3). Więcej wariantów = mniej "
                     "„czcionkowy” wygląd.")

    st.divider()
    c1, c2, c3 = st.columns(3)
    with c1:
        _step(1, "Zbierz swoje litery", not missing,
              "Pisz litery na ekranie (rysik, palec, myszka) albo wydrukuj arkusz, wypełnij go długopisem "
              "i wgraj skan. Wystarczy jeden sposób.")
        if st.button("✏️ Pisz litery", key="start_draw", width="stretch", type="primary" if missing else "secondary"):
            go_to("Pisz litery")
        if st.button("🖨️ Arkusz do druku", key="start_sheet", width="stretch"):
            go_to("Arkusz do druku")
    with c2:
        _step(2, "Sprawdź bibliotekę", variants > 0 and not missing,
              "Zobacz wszystkie litery, popraw albo usuń nieudane i sprawdź, których znaków jeszcze brakuje.")
        if st.button("🔤 Biblioteka liter", key="start_library", width="stretch"):
            go_to("Biblioteka liter")
    with c3:
        _step(3, "Napisz notatkę", False,
              "Wpisz tekst (Markdown) i wzory (`$…$`), wybierz papier i pobierz PDF. Brakujące znaki są zawsze "
              "zgłaszane w ostrzeżeniach.")
        if st.button("📝 Notatka", key="start_note", width="stretch", type="secondary" if missing else "primary"):
            go_to("Notatka")
    st.divider()
    st.caption("Masz zeszyty z notatkami? Litery można też wyciąć ze skanów — ekran „Skany notatek” "
               "(dla zaawansowanych). Pomoc i składnia notatek: ekran „Pomoc”.")
