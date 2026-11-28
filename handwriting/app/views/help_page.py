"""Help screen (Polish): workflow, note syntax, star, privacy and troubleshooting."""

from __future__ import annotations

import streamlit as st

from handwriting.app.star import steps_markdown
from handwriting.core.context import AppContext
from handwriting.project import REPO_URL

WORKFLOW = """
1. **Start** — utwórz profil pisma (np. „Moje pismo”). Profil to zestaw Twoich liter.
2. **Zbierz litery** — wybierz jeden sposób:
   - **Pisz litery**: rysujesz znaki na ekranie (rysik, palec, myszka). Kolejka podsuwa brakujące znaki.
   - **Arkusz do druku**: pobierasz PDF, wypełniasz długopisem, skanujesz lub fotografujesz i wgrywasz.
     Litery trafiają do biblioteki same.
3. **Biblioteka liter** — sprawdź litery, usuń nieudane, zobacz, czego brakuje (zakładka „Pokrycie alfabetu”).
4. **Notatka** — wpisz tekst i wzory, wybierz papier, kliknij **Generuj**, pobierz PDF lub PNG.
   Pojedynczą linię lub stronę możesz wygenerować od nowa („Regeneruj”).

Każdy znak warto napisać 2–3 razy: generator miesza warianty, więc tekst nie wygląda jak czcionka.

**Dla zaawansowanych:** „Skany notatek” wycina litery z Twoich zeszytów (wgraj skany → przepisz linie →
„Biblioteka liter” → „Wytnij znaki z zatwierdzonych linii”).
"""

SYNTAX = r"""
```
# Nagłówek 1        ## Nagłówek 2        ### Nagłówek 3
Zwykły akapit. Kolejne linie akapitu są łączone,
linia zakończona znakiem \ wymusza nowy wiersz.

- punkt listy
  - podpunkt (wcięcie 2 spacje)
1. lista numerowana

Wzór w tekście: $a^2 + b^2 = c^2$     (dolar jako znak: \$)

$$
\int_0^1 x^2\,dx = \frac{1}{3}
$$

---                (odręczna kreska pozioma)
\newpage           (nowa strona)
```

LaTeX to **podzbiór**: ułamki, indeksy, pierwiastki, sumy, całki, granice, nawiasy `\left( \right)`, litery
greckie, relacje i strzałki. Nie ma macierzy, `align`, `\mathbb` ani własnych makr — taki wzór zostanie napisany
jako zwykły tekst z ostrzeżeniem. Pełna lista: „Notatka” → „Pojedynczy wzór” → „Obsługiwana składnia”.
"""

PRIVACY = """
- Aplikacja działa lokalnie. Twoje litery, skany i notatki **nie są nigdzie wysyłane**.
- Interfejs nasłuchuje tylko na tym komputerze (127.0.0.1).
- Wyjątek, domyślnie wyłączony: **rozpoznawanie tekstu przez Claude** (Ustawienia → „Rozpoznawanie pisma”).
  Po włączeniu przycisk „✨ Rozpoznaj tekst” wysyła do API Anthropic obrazy wskazanych linii — tylko je.
- Folder `data/` zawiera Twoje pismo. Nie wrzucaj go do repozytorium ani do internetu.
"""

FAQ = """
**W notatce są znaki ze zwykłej czcionki albo ramki □.** Brakuje tych znaków w bibliotece. Lista jest
w „⚠️ Ostrzeżenia” pod podglądem — dopisz je w „Pisz litery”.

**Litery mają różną wielkość lub skaczą.** Usuń odstające warianty w „Biblioteka liter” albo zostaw włączone
„Ujednolić bibliotekę” (Notatka → „Naturalność pisma”).

**Arkusz się nie wczytuje.** Na zdjęciu muszą być widoczne 4 czarne kwadraty w rogach. Skanuj w 300 dpi,
drukuj w skali 100 %, nie zaginaj kartki.

**Pismo wygląda zbyt równo albo zbyt chaotycznie.** Notatka → „Naturalność pisma”: każdy efekt ma własny
przełącznik i suwak; przy tym samym seedzie zmienia się tylko ten efekt.

Więcej (po angielsku): `docs/TROUBLESHOOTING.md` w repozytorium oraz `python -m handwriting.cli diagnose`.
"""


def render(ctx: AppContext) -> None:
    st.title("Pomoc")
    tabs = st.tabs(["Jak zacząć", "Składnia notatek", "Gwiazdka ⭐", "Prywatność", "Problemy"])
    with tabs[0]:
        st.markdown(WORKFLOW)
        st.markdown("Wiersz poleceń: `python -m handwriting.cli --help` (te same operacje bez interfejsu).")
    with tabs[1]:
        st.markdown(SYNTAX)
    with tabs[2]:
        st.markdown("Projekt jest darmowy. Jeśli Ci się przydaje, zostaw gwiazdkę na GitHubie — pomaga to innym "
                    "znaleźć projekt. Gwiazdkę daje się w przeglądarce (potrzebne darmowe konto GitHub; "
                    "z aplikacji można korzystać bez konta):")
        st.markdown(steps_markdown())
        st.link_button("Otwórz stronę projektu", REPO_URL)
    with tabs[3]:
        st.markdown(PRIVACY)
    with tabs[4]:
        st.markdown(FAQ)
    st.caption(f"Katalog projektu: {ctx.workspace.root}")
