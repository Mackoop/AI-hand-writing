"""Settings: profiles, line recognition by Claude, folders, diagnostics."""

from __future__ import annotations

import streamlit as st

from handwriting.app.common import create_profile_form, current_profile, guard, select_profile
from handwriting.core.context import AppContext


def _profiles(ctx: AppContext) -> None:
    profiles = ctx.profiles.list()
    left, right = st.columns([2, 1])
    with left:
        st.subheader("Profile pisma")
        st.caption("Każdy profil ma osobne litery, skany i wyniki — profile się nie mieszają.")
        if profiles:
            rows = []
            for p in profiles:
                stats = ctx.repo.stats(p.id)
                rows.append({"nazwa": p.name, "id": p.id, "glify": stats["glyphs"], "skany (strony)": stats["pages"]})
            st.dataframe(rows, hide_index=True)
        else:
            st.info("Nie ma jeszcze żadnego profilu.")
    with right:
        st.markdown("**Nowy profil**")
        create_profile_form(ctx, key="settings_create_profile")
    profile = current_profile(ctx)
    if profile is None:
        return
    st.markdown(f"**Wybrany profil: {profile.name}**")
    c1, c2 = st.columns(2)
    with c1:
        new_name = st.text_input("Nazwa profilu", value=profile.name, key=f"rename_{profile.id}")
        if st.button("Zmień nazwę") and new_name != profile.name:
            with guard():
                ctx.profiles.rename(profile.id, new_name)
                st.rerun()
        description = st.text_area("Opis", value=profile.description, key=f"desc_{profile.id}")
        if st.button("Zapisz opis"):
            with guard():
                ctx.profiles.update(profile.id, description=description)
                st.success("Zapisano.")
    with c2:
        st.markdown("**Usuwanie profilu**")
        permanent = st.checkbox("Usuń pliki trwale (skany, litery, wyniki) zamiast przenosić do kosza",
                                key=f"perm_{profile.id}")
        confirm = st.text_input(f"Aby potwierdzić, wpisz identyfikator profilu: {profile.id}",
                                key=f"confirm_{profile.id}")
        if st.button("Usuń profil", disabled=confirm != profile.id):
            with guard():
                trash = ctx.profiles.delete(profile.id, permanent=permanent)
                select_profile(None)
                st.success("Usunięto profil." + (f" Pliki przeniesiono do {trash}" if trash else ""))
                st.rerun()


def _transcription(ctx: AppContext) -> None:
    import os

    st.subheader("Rozpoznawanie pisma (Claude)")
    cfg = ctx.config.transcription
    st.markdown(
        "Przycisk **✨ Rozpoznaj tekst** na ekranie „Skany notatek” wysyła obrazy wybranych linii do API "
        "Anthropic (model Claude), a odczytany tekst wpisuje jako propozycję transkrypcji — Ty ją sprawdzasz i "
        "zatwierdzasz. To **jedyna funkcja aplikacji, która wysyła dane poza ten komputer**: tylko obrazy linii, "
        "które sam(a) wskażesz, i tylko po kliknięciu. Wymaga klucza API z "
        "[console.anthropic.com](https://console.anthropic.com) (płatne za użycie; linia notatek to zwykle "
        "ułamek centa).")
    env_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    with st.form("transcription"):
        enabled = st.checkbox("Włącz rozpoznawanie tekstu przez Claude (zgadzam się na wysyłanie obrazów linii "
                              "do Anthropic)", cfg.enabled)
        saved = f"zapisany (…{cfg.api_key[-4:]})" if cfg.api_key else (
            "brak — użyty zostanie ANTHROPIC_API_KEY ze środowiska" if env_key else "brak")
        key = st.text_input(f"Klucz API Anthropic — {saved}", type="password", placeholder="sk-ant-…",
                            help="Zapisywany w configs/local.yaml (plik lokalny, niewersjonowany). Puste pole = "
                                 "bez zmian.")
        forget = st.checkbox("Usuń zapisany klucz", disabled=not cfg.api_key)
        c1, c2, c3 = st.columns(3)
        models = ["claude-opus-5", "claude-sonnet-5"]
        model = c1.selectbox("Model", models, index=models.index(cfg.model),
                             format_func=lambda m: {"claude-opus-5": "Claude Opus 5 (najdokładniejszy)",
                                                    "claude-sonnet-5": "Claude Sonnet 5 (tańszy)"}[m])
        efforts = ["low", "medium", "high"]
        effort = c2.selectbox("Staranność", efforts, index=efforts.index(cfg.effort),
                              format_func=lambda e: {"low": "niska (najszybciej)", "medium": "średnia",
                                                     "high": "wysoka (trudne pismo)"}[e],
                              help="Ile model „zastanawia się” nad trudnymi fragmentami. Wyższa = wolniej i drożej.")
        parallel = c3.number_input("Równoległe zapytania", 1, 16, cfg.parallel_requests,
                                   help="Ile linii rozpoznawać naraz. Zmniejsz, jeśli pojawiają się błędy limitu.")
        if st.form_submit_button("Zapisz ustawienia rozpoznawania", type="primary"):
            with guard():
                api_key = None if forget else (key.strip() or cfg.api_key)
                ctx.save_user_settings({"transcription": {"enabled": enabled, "api_key": api_key, "model": model,
                                                          "effort": effort, "parallel_requests": int(parallel)}})
                st.success(f"Zapisano w {ctx.local_config_path()}.")
    if cfg.enabled and not (cfg.api_key or env_key):
        st.warning("Rozpoznawanie jest włączone, ale nie ma klucza API — wklej go powyżej.")


def _paths(ctx: AppContext) -> None:
    st.subheader("Katalogi")
    ws = ctx.workspace
    st.dataframe([{"co": name, "ścieżka": str(path)} for name, path in (
        ("Projekt", ws.root), ("Dane i baza", ws.data_dir), ("Wyniki (PNG/PDF)", ws.outputs_dir),
        ("Logi", ws.logs_dir))], hide_index=True)
    st.caption("Ścieżki zmienisz w configs/local.yaml (sekcja paths) — wymaga ponownego uruchomienia aplikacji. "
               "Przeniesienie danych: skopiuj cały katalog data (ścieżki w bazie są względne).")


def _diagnostics(ctx: AppContext) -> None:
    from handwriting.diagnostics import run_diagnostics

    st.subheader("Diagnostyka")
    if st.button("Uruchom diagnostykę środowiska"):
        with guard(), st.spinner("Sprawdzanie…"):
            checks = run_diagnostics(ctx.config, ctx.workspace.root)
            icons = {"ok": "✅", "warn": "⚠️", "error": "❌", "info": "ℹ️"}
            st.dataframe([{"": icons[c.status], "grupa": c.group, "test": c.name, "wynik": c.message,
                           "wskazówka": c.hint} for c in checks], hide_index=True)
    log_path = ctx.workspace.logs_dir / "app.log"
    if log_path.exists():
        with st.expander("Ostatnie wpisy logs/app.log"):
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
            st.code("\n".join(lines), language="text")


def render(ctx: AppContext) -> None:
    st.title("Ustawienia")
    tab_profiles, tab_claude, tab_system = st.tabs(["Profile", "Rozpoznawanie pisma (Claude)",
                                                    "Katalogi i diagnostyka"])
    with tab_profiles:
        _profiles(ctx)
    with tab_claude:
        _transcription(ctx)
    with tab_system:
        _paths(ctx)
        _diagnostics(ctx)
