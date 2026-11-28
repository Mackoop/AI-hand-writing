"""Requests for a GitHub star: a dialog once per session at start-up and a card in the sidebar.

Nothing is enforced and nothing is sent anywhere. The app only links to the
repository page; the person stars it in their own browser (that needs a free
GitHub account, the app itself does not). "Gwiazdka już jest" stores
``ui.star_acknowledged`` in configs/local.yaml and stops the requests.
"""

from __future__ import annotations

import streamlit as st

from handwriting.app.common import guard
from handwriting.core.context import AppContext
from handwriting.project import PROJECT_NAME, REPO_URL, STAR_STEPS

SHOWN_KEY = "_star_prompt_shown"


def steps_markdown() -> str:
    return "\n".join(f"{i}. {step}" for i, step in enumerate(STAR_STEPS, start=1))


def _acknowledge(ctx: AppContext) -> None:
    # a callback: runs before the next script run, also when the dialog is not drawn again
    with guard():
        ctx.save_user_settings({"ui": {"star_acknowledged": True}})


@st.dialog("⭐ Mała prośba")
def _dialog(ctx: AppContext) -> None:
    st.markdown(f"**{PROJECT_NAME}** jest darmowy do nauki i użytku niekomercyjnego. Jeśli Ci się przyda, "
                "zostaw gwiazdkę na GitHubie — to 10 sekund, a pomaga innym studentom znaleźć projekt.")
    st.markdown(steps_markdown())
    st.link_button("Otwórz stronę projektu", REPO_URL, type="primary", width="stretch")
    c1, c2 = st.columns(2)
    done = c1.button("Gwiazdka już jest ⭐", width="stretch", on_click=_acknowledge, args=(ctx,))
    later = c2.button("Później", width="stretch")
    if done or later:
        st.rerun()  # closes the dialog


def startup_prompt(ctx: AppContext) -> None:
    """Open the dialog once per browser session until the person says the star is there."""
    if ctx.config.ui.star_acknowledged or st.session_state.get(SHOWN_KEY):
        return
    st.session_state[SHOWN_KEY] = True
    _dialog(ctx)


def sidebar_card(ctx: AppContext) -> None:
    if ctx.config.ui.star_acknowledged:
        st.caption(f"Dziękuję za gwiazdkę! ⭐ [{PROJECT_NAME} na GitHubie]({REPO_URL})")
        return
    with st.container(border=True):
        st.markdown("**⭐ Przydaje się?**")
        st.caption("Zostaw gwiazdkę: otwórz stronę projektu, zaloguj się na GitHubie i kliknij „☆ Star”.")
        st.link_button("Otwórz GitHub", REPO_URL, width="stretch")


def inline_request(ctx: AppContext) -> None:
    """One line under generated results."""
    if not ctx.config.ui.star_acknowledged:
        st.caption(f"⭐ Przydało się? [Zostaw gwiazdkę na GitHubie]({REPO_URL}) — dziękuję!")
