"""Shared helpers of the Streamlit views (context, profile selection, errors)."""

from __future__ import annotations

import contextlib
import logging
import os
from collections.abc import Iterator
from pathlib import Path

import streamlit as st

from handwriting.core.context import AppContext, load_app_context
from handwriting.core.errors import HandwritingError
from handwriting.core.paths import project_root
from handwriting.core.profiles import Profile

log = logging.getLogger(__name__)

PROFILE_KEY = "profile_id"


@st.cache_resource(show_spinner=False)
def _context(root: str, config: str | None) -> AppContext:
    return load_app_context(Path(root), config, log_channel="app")


def get_context() -> AppContext:
    """Application context of this Streamlit server (created once)."""
    root = os.environ.get("HANDWRITING_HOME") or str(project_root())
    return _context(str(Path(root).resolve()), os.environ.get("HANDWRITING_CONFIG") or None)


@st.cache_resource(show_spinner=False)
def _service(root: str, config: str | None):
    from handwriting.generation.service import GenerationService

    return GenerationService(_context(root, config))


def get_service():
    """Generation service shared by all views (keeps one model loaded)."""
    root = os.environ.get("HANDWRITING_HOME") or str(project_root())
    return _service(str(Path(root).resolve()), os.environ.get("HANDWRITING_CONFIG") or None)


def show_error(exc: Exception) -> None:
    if isinstance(exc, HandwritingError):
        st.error(exc.message)
        problems = getattr(exc, "problems", None) or getattr(exc, "missing", None)
        if problems:
            st.markdown("\n".join(f"- {p}" for p in problems[:20]))
        if exc.hint:
            st.info(f"Wskazówka: {exc.hint}")
    else:
        log.exception("Nieoczekiwany błąd w interfejsie")
        st.error(f"Nieoczekiwany błąd: {type(exc).__name__}: {exc}")
        st.caption("Szczegóły zapisano w logs/app.log.")


@contextlib.contextmanager
def guard() -> Iterator[None]:
    """Show errors of an action in the UI instead of crashing the page."""
    try:
        yield
    except Exception as exc:  # noqa: BLE001 - UI boundary
        show_error(exc)


def current_profile(ctx: AppContext) -> Profile | None:
    profile_id = st.session_state.get(PROFILE_KEY)
    if profile_id and ctx.profiles.exists(profile_id):
        return ctx.profiles.get(profile_id)
    return None


def require_profile(ctx: AppContext) -> Profile | None:
    profile = current_profile(ctx)
    if profile is None:
        st.warning("Najpierw utwórz profil pisma na ekranie „Start”.")
    return profile


def select_profile(profile_id: str | None) -> None:
    """Change the active profile (the sidebar picks it up on the next rerun)."""
    st.session_state[PROFILE_KEY] = profile_id
    st.session_state["_pending_profile"] = profile_id


def go_to(page: str) -> None:
    """Switch the screen on the next rerun (used by buttons on other screens)."""
    st.session_state["_pending_page"] = page
    st.rerun()


def create_profile_form(ctx: AppContext, key: str = "create_profile") -> None:
    """Form that creates a profile and makes it the active one."""
    with st.form(key, clear_on_submit=True):
        name = st.text_input("Nazwa", placeholder="np. Moje pismo")
        if st.form_submit_button("Utwórz profil", type="primary"):
            with guard():
                profile = ctx.profiles.create(name)
                select_profile(profile.id)
                st.rerun()


def config_files(ctx: AppContext, pattern: str) -> list[Path]:
    """YAML presets from the workspace ``configs`` folder (or the source checkout)."""
    from handwriting.core.paths import PACKAGE_DIR

    for directory in (ctx.workspace.configs_dir, PACKAGE_DIR.parent / "configs"):
        found = sorted(directory.glob(pattern)) if directory.exists() else []
        if found:
            return found
    return []
