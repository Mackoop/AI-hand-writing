"""Single LaTeX formulas in the profile's handwriting + syntax reference (mode of the Notatka screen)."""

from __future__ import annotations

import streamlit as st

from handwriting.app.common import get_service, guard
from handwriting.app.views.generator import load_settings, save_settings, variation_settings
from handwriting.core.context import AppContext
from handwriting.core.errors import LatexParseError

EXAMPLES = {
    "Ułamek": r"\frac{x+1}{2}",
    "Całka": r"\int_0^1 x^2\,dx = \frac{1}{3}",
    "Suma szeregu": r"\sum_{n=1}^{\infty} \frac{1}{n^2} = \frac{\pi^2}{6}",
    "Granica": r"\lim_{x \to 0} \frac{\sin x}{x} = 1",
    "Pierwiastek": r"\sqrt{a^2 + b^2}",
    "Nawiasy": r"\left( \frac{a}{b} \right)^2 \leq \alpha + \beta",
    "Pochodna": r"f'(x) = \frac{\partial f}{\partial x}",
    "Zbiory": r"A \cup B \subseteq \{x \in X : x \geq 0\}",
    "Dwumian": r"\binom{n}{k} = \frac{n!}{k!\,(n-k)!}",
}

UNSUPPORTED = ("macierze i tablice (\\begin{matrix}, array, cases, align), \\mathbb/\\mathcal i inne kroje, "
               "kolory, \\over, definicje makr (\\newcommand), wieloliniowe środowiska. Taki wzór zostanie "
               "napisany jako zwykły tekst z ostrzeżeniem.")


def _reference() -> None:
    from handwriting.math import symbols as S

    def table(mapping: dict) -> str:
        return " • ".join(f"`\\{k}` {v}" for k, v in mapping.items())

    st.markdown("**Struktury:** `\\frac{a}{b}` (także dfrac, tfrac), `x^2`, `x_i`, `x_i^2`, `\\sqrt{x}`, "
                "`\\sqrt[3]{x}`, `\\binom{n}{k}`, `\\left( … \\right)` z `( ) [ ] \\{ \\} | \\langle \\rangle "
                "\\lfloor \\rfloor \\lceil \\rceil`, grupy `{…}`, `\\text{…}`, akcenty "
                + ", ".join(f"`\\{a}`" for a in sorted(S.ACCENTS)))
    st.markdown("**Duże operatory** (granice nad/pod w trybie blokowym `$$`): "
                + " • ".join(f"`\\{k}` {v[0]}" for k, v in S.BIG_OPERATORS.items()))
    st.markdown("**Funkcje:** " + ", ".join(f"`\\{k}`" for k in S.FUNCTIONS))
    st.markdown("**Litery greckie:** " + table(S.GREEK))
    st.markdown("**Działania:** " + table(S.BINARY))
    st.markdown("**Relacje i strzałki:** " + table(S.RELATIONS))
    st.markdown("**Symbole:** " + table({k: v for k, v in S.ORDINARY.items() if k.isalpha()}))
    st.markdown("**Odstępy:** `\\,` `\\:` `\\;` `\\!` `\\quad` `\\qquad`")
    st.warning("To jest udokumentowany **podzbiór** LaTeX, nie pełny LaTeX. Nieobsługiwane m.in.: " + UNSUPPORTED)


def render_body(ctx: AppContext, profile) -> None:
    """One LaTeX formula in the profile's handwriting (the "Wzór" mode of the Notatka screen)."""
    st.caption("Wzór LaTeX składany z Twoich liter (ułamki, indeksy, pierwiastki, sumy, całki). Znaki bez glifu "
               "(np. ∫, ∑, ∞) są rysowane proceduralnie lub czcionką — zawsze z ostrzeżeniem. "
               "W notatce: `$…$` w tekście, `$$…$$` jako osobny blok.")
    example = st.selectbox("Przykład", ["(własny)"] + list(EXAMPLES))
    if example != "(własny)" and st.session_state.get("math_example") != example:
        st.session_state["math_example"] = example
        st.session_state["math_src"] = EXAMPLES[example]
    st.session_state.setdefault("math_src", EXAMPLES["Całka"])
    latex = st.text_input("Wzór LaTeX (bez znaków $)", key="math_src")
    c1, c2 = st.columns(2)
    display = c1.toggle("Styl blokowy (jak `$$…$$` w notatce)", value=True)
    seed = c2.number_input("Seed", 0, 2**31 - 1, 7)
    config = None
    with guard():
        data = load_settings(ctx)
        with st.expander("Zmienność pisma i glify"):
            st.caption("Ustawienia wspólne z notatką (tak jak wielkość pisma, dpi i kolory) — zmiana tutaj "
                       "działa też na notatki.")
            variation_settings(data["variation"], data["glyph"], line_effects=False)
        config = save_settings(data)
    if config is not None and latex.strip():
        from handwriting.export.png import page_png_bytes
        from handwriting.generation.service import ink_to_image

        try:
            ink = get_service().render_formula(profile.id, latex, config, seed=int(seed), display=display)
        except LatexParseError as exc:
            st.error(exc.message)
            if exc.position is not None:
                st.code(latex + "\n" + " " * max(0, exc.position) + "^", language="text")
            if exc.hint:
                st.info(exc.hint)
        else:
            left, right = st.columns([3, 2])
            image = ink_to_image(ink, config)
            left.image(image, caption="Pismo profilu")
            with right:
                st.caption("Podgląd składni (KaTeX, do porównania struktury):")
                with guard():
                    st.latex(latex)
            st.download_button("Pobierz PNG", page_png_bytes(image, config.page.dpi), file_name="wzor.png",
                               mime="image/png")
            warnings = list(dict.fromkeys(ink.warnings))
            if warnings:
                with st.expander(f"⚠️ Ostrzeżenia ({len(warnings)})"):
                    for w in warnings:
                        st.markdown(f"- {w}")
    with st.expander("Obsługiwana składnia", expanded=False):
        _reference()
