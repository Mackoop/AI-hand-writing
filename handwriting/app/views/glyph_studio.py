"""Pisz litery: draw glyph variants (stylus, finger or mouse) and edit the glyph library."""

from __future__ import annotations

import html
from dataclasses import dataclass

import cv2
import numpy as np
import streamlit as st
from PIL import Image

from handwriting.app.common import guard, require_profile, show_error
from handwriting.app.components.ink_canvas import ink_canvas
from handwriting.core.charset import CATEGORIES, all_supported_chars
from handwriting.core.context import AppContext
from handwriting.core.errors import HandwritingError
from handwriting.core.ink import paste_max
from handwriting.data.glyph_capture import (
    DEFAULT_PEN_WIDTH,
    GLYPH_STATUSES,
    GlyphCaptureService,
    glyph_needs,
    library_signature,
    preview_text,
)
from handwriting.generation.glyph_library import GlyphLibrary
from handwriting.utils.images import load_gray

SOURCE_LABELS = {"sheet": "arkusz", "line": "wycięty z linii", "manual": "obrazek", "canvas": "iPad"}
STATUS_LABELS = {"approved": "✅ w użyciu", "pending": "⏳ do sprawdzenia", "rejected": "❌ odrzucony"}
CATEGORY_LABELS = {c.key: c.label for c in CATEGORIES}
DEFAULT_CATEGORIES = ["lower", "upper", "digits", "punctuation", "brackets", "extra_latin"]
CARD_X_HEIGHT = 30  # thumbnails share one scale, so size differences between variants are visible
EDIT_X_HEIGHT = 70
PAPER = (253, 252, 248)
INK = (27, 42, 107)
FLASH = "gs_flash"


@dataclass(frozen=True)
class LibraryStatus:
    library: GlyphLibrary  # approved glyphs as stored
    skipped: dict[str, str]  # variant id → why generation does not use it
    usable: dict[str, int]  # char → variants used by generation
    pen_width: float  # pen width × x-height


def library_status(ctx: AppContext, profile_id: str) -> LibraryStatus:
    """Harmonised view of the profile's library (cached until a glyph changes)."""
    key = (profile_id, library_signature(ctx, profile_id))
    cached = st.session_state.get("gs_library")
    if cached and cached[0] == key:
        return cached[1]
    library = GlyphLibrary.from_repository(ctx.repo, profile_id)
    harmonized = library.harmonized()
    report = harmonized.report
    skipped = {vid: reason for items in report.rejected.values() for vid, reason in items} if report else {}
    pen = report.stroke_width if report and report.stroke_width > 0 and len(library) >= 3 else DEFAULT_PEN_WIDTH
    status = LibraryStatus(library, skipped, {c: len(vs) for c, vs in harmonized.items()}, pen)
    st.session_state["gs_library"] = (key, status)
    return status


def glyph_card(alpha: np.ndarray, baseline: float, x_height: float, x_height_px: float = CARD_X_HEIGHT,
               min_width: int = 84) -> np.ndarray:
    """Glyph on paper with its baseline (red) and x-height (green) lines at a common scale."""
    s = x_height_px / max(x_height, 1e-3)
    h, w = alpha.shape
    small = cv2.resize(alpha, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    height, base = int(x_height_px * 3.6), int(round(x_height_px * 2.3))
    width = max(min_width, small.shape[1] + 16)
    mask = np.zeros((height, width), np.uint8)
    paste_max(mask, small, (width - small.shape[1]) // 2, int(round(base - baseline * s)))
    rgb = np.empty((height, width, 3), np.float32)
    rgb[...] = PAPER
    rgb[base - int(round(x_height_px))] = (120, 190, 120)
    rgb[base] = (225, 90, 80)
    a = mask.astype(np.float32)[..., None] / 255.0
    return (rgb * (1.0 - a) + np.array(INK, np.float32) * a).astype(np.uint8)


def _flash(text: str) -> None:
    st.session_state[FLASH] = text


def _styles(focus: bool) -> None:
    sidebar = "[data-testid='stSidebar']{display:none!important}" if focus else ""
    st.markdown(
        f"""
        <style>
        {sidebar}
        .block-container{{max-width:1180px;padding-top:1.4rem;padding-bottom:4rem}}
        .glyph-target{{display:flex;align-items:center;gap:1.4rem;background:#fffaf0;border:1px solid #e4dfd2;
          border-left:6px solid #ec6b43;border-radius:4px 18px 18px 4px;padding:.6rem 1.25rem;margin:.4rem 0 .8rem}}
        .glyph-char{{font-family:Georgia,'Times New Roman',serif;font-size:4.2rem;line-height:1;color:#142c3d;
          min-width:4.5rem;text-align:center}}
        .glyph-meta{{color:#63727a;font-size:.98rem;line-height:1.5}}
        .glyph-meta b{{color:#142c3d}}
        </style>
        """,
        unsafe_allow_html=True,
    )


# ------------------------------------------------------------------ choosing the character


def _choose_char(ctx: AppContext, profile_id: str, status: LibraryStatus) -> str | None:
    c1, c2 = st.columns([3, 1])
    modes = {"needs": "Uzupełniaj braki", "pick": "Wybrany znak"}
    mode = c1.segmented_control("Tryb", list(modes), format_func=modes.get, default="needs", required=True,
                                key="gs_mode")
    c2.toggle("Pełny ekran", key="gs_focus", help="Ukrywa panel boczny — wygodne na iPadzie.")
    categories = st.pills("Zakres znaków", list(CATEGORY_LABELS), format_func=CATEGORY_LABELS.get,
                          selection_mode="multi", default=DEFAULT_CATEGORIES, key="gs_categories")

    if mode == "needs":
        needs = glyph_needs(status.usable, list(categories) or None)
        if needs:
            skipped = st.session_state.setdefault("gs_skipped", [])
            queue = [n for n in needs if n.char not in skipped] or needs
            need = queue[0]
            _target_card(need.char, status, ctx.repo.glyph_counts(profile_id).get(need.char, 0), need.target)
            b1, b2 = st.columns([1, 4])
            if b1.button("Pomiń znak", width="stretch"):
                skipped.append(need.char)
                st.rerun()
            b2.caption("Dalej w kolejce: " + "  ".join(n.char for n in queue[1:25]))
            return need.char
        st.success("Każdy znak z wybranego zakresu ma już zalecaną liczbę wariantów. Wybierz znak ręcznie, "
                   "żeby dodać kolejne.")

    counts = ctx.repo.glyph_counts(profile_id)
    options = list(all_supported_chars()) + sorted(set(counts) - set(all_supported_chars()))
    p1, p2 = st.columns([2, 1])
    char = p1.selectbox("Znak", options, key="gs_char",
                        format_func=lambda c: f"{c}    ({status.usable.get(c, 0)} w użyciu)")
    custom = p2.text_input("…albo wpisz dowolny znak", max_chars=1, key="gs_custom").strip()
    char = custom or char
    _target_card(char, status, counts.get(char, 0), None)
    return char


def _target_card(char: str, status: LibraryStatus, approved: int, target: int | None) -> None:
    usable = status.usable.get(char, 0)
    goal = f" · cel: <b>{target}</b>" if target else ""
    skipped = approved - usable if approved > usable else 0
    note = f" · pomijane przy generowaniu: <b>{skipped}</b>" if skipped else ""
    st.markdown(
        f"<div class='glyph-target'><div class='glyph-char'>{html.escape(char)}</div><div class='glyph-meta'>"
        f"W użyciu: <b>{usable}</b>{goal}{note}<br>Napisz znak po jednym razie w każdej komórce — "
        f"zwyczajnie, jak w notatkach, nie kaligraficznie.</div></div>",
        unsafe_allow_html=True,
    )


# ------------------------------------------------------------------ drawing


def _capture(ctx: AppContext, profile_id: str, char: str, status: LibraryStatus) -> None:
    c1, c2 = st.columns(2)
    cells = c1.slider("Wariantów na jednym płótnie", 1, 5, 3, key="gs_cells")
    size = c2.slider("Wielkość liter na płótnie", 40, 110, 70, 5, key="gs_size",
                     help="Tylko wygoda pisania — zapisane glify i tak są skalowane do wielkości pisma na stronie.")
    nonce = int(st.session_state.get("gs_nonce", 0))
    payload = ink_canvas(key=f"gs_ink_{profile_id}_{ord(char)}_{cells}_{size}_{nonce}", height=int(size * 3.4),
                         line_count=1, x_height=size, cells=cells, save_label="Zapisz do biblioteki →",
                         hint="Jeden znak w każdej komórce")
    if payload and payload.get("token") != st.session_state.get("gs_last_token"):
        st.session_state["gs_last_token"] = payload.get("token")
        try:
            glyphs = GlyphCaptureService(ctx).save(profile_id, char, payload, pen_width=status.pen_width)
        except Exception as exc:  # UI boundary: keep the drawing, show a readable error
            show_error(exc)
        else:
            _flash(f"Dodano {len(glyphs)} × „{char}” do biblioteki.")
            st.session_state["gs_nonce"] = nonce + 1
            st.rerun()
    st.caption("Grubość kreski zapisanych glifów jest dopasowana do reszty biblioteki; nacisk rysika zmienia ją "
               "tylko nieznacznie.")


# ------------------------------------------------------------------ variants


def variants_panel(ctx: AppContext, profile_id: str, char: str, status: LibraryStatus, prefix: str = "gs") -> None:
    """Grid of all variants of ``char`` (any status) with an edit panel."""
    glyphs = [g for s in GLYPH_STATUSES for g in ctx.repo.list_glyphs(profile_id, status=s, char=char)]
    st.subheader(f"Warianty „{char}” w bibliotece ({len(glyphs)})")
    if not glyphs:
        st.info("Brak wariantów tego znaku.")
        return
    st.caption("Czerwona linia: linia bazowa, zielona: górna granica małych liter. Wszystkie miniatury mają tę samą "
               "skalę, więc od razu widać wariant za duży, za mały albo przesunięty.")
    per_row = 6
    for start in range(0, len(glyphs), per_row):
        cols = st.columns(per_row)
        for col, glyph in zip(cols, glyphs[start: start + per_row]):
            with col:
                with guard():
                    alpha = load_gray(ctx.workspace.abs(glyph.image_path))
                    st.image(glyph_card(alpha, glyph.baseline, glyph.x_height))
                st.caption(f"{SOURCE_LABELS.get(glyph.source, glyph.source)} · {STATUS_LABELS.get(glyph.status, '')}")
                if glyph.id in status.skipped:
                    st.caption(f"⚠️ pomijany: {status.skipped[glyph.id]}")
                if st.button("✏️ Edytuj", key=f"{prefix}_edit_{glyph.id}", width="stretch"):
                    st.session_state[f"{prefix}_edit"] = glyph.id
                use = glyph.status != "approved"
                if st.button("✅ Użyj" if use else "Nie używaj", key=f"{prefix}_use_{glyph.id}", width="stretch",
                             help="Przywraca wariant do generowania." if use else "Odrzuca wariant (plik zostaje)."):
                    with guard():
                        GlyphCaptureService(ctx).edit(glyph.id, status="approved" if use else "rejected")
                        st.rerun()
    _editor(ctx, profile_id, prefix)


def _set_state(key: str, value) -> None:
    st.session_state[key] = value


def _close_editor(prefix: str, glyph_id: str) -> None:
    st.session_state.pop(f"{prefix}_edit", None)
    for key in [k for k in st.session_state if str(k).startswith(f"{prefix}_{glyph_id}_")]:
        del st.session_state[key]


def _editor(ctx: AppContext, profile_id: str, prefix: str) -> None:
    edit_key = f"{prefix}_edit"
    glyph_id = st.session_state.get(edit_key)
    if not glyph_id:
        return
    try:
        glyph = ctx.repo.get_glyph(glyph_id)
    except HandwritingError:
        st.session_state.pop(edit_key, None)
        return
    if glyph.profile_id != profile_id:
        st.session_state.pop(edit_key, None)
        return
    alpha = load_gray(ctx.workspace.abs(glyph.image_path))
    st.markdown(f"#### Edycja wariantu „{html.escape(glyph.char)}” · {SOURCE_LABELS.get(glyph.source, glyph.source)}")
    left, right = st.columns([1, 1.4])
    k = f"{prefix}_{glyph.id}"
    ys = np.flatnonzero((alpha > 60).any(axis=1))
    ink_bottom = float(ys.max() + 1) if ys.size else float(glyph.baseline)
    with right:
        new_char = st.text_input("Znak (zmień, jeśli wariant jest źle podpisany)", value=glyph.char, max_chars=1,
                                 key=f"{k}_char")
        lo, hi = min(0.0, glyph.baseline), max(2.0 * glyph.height, glyph.baseline)
        st.session_state.setdefault(f"{k}_base", float(glyph.baseline))  # the "snap" button writes this key
        baseline = st.slider("Linia bazowa (px od góry obrazka)", float(lo), float(hi), step=0.5, key=f"{k}_base")
        xh_hi = max(2.5 * glyph.x_height, 1.5 * glyph.height)
        x_height = st.slider("Wysokość małej litery (x-height, px)", 1.0, float(xh_hi), float(glyph.x_height), 0.5,
                             key=f"{k}_xh")
        state = st.segmented_control("Status", list(GLYPH_STATUSES), format_func=STATUS_LABELS.get,
                                     default=glyph.status, required=True, key=f"{k}_status")
        st.button("⤓ Postaw na linii (dół tuszu = linia bazowa)", key=f"{k}_snap", on_click=_set_state,
                  args=(f"{k}_base", min(max(ink_bottom, lo), hi)),
                  help="Dla liter bez zejścia pod linię (a, n, o, cyfry…).")
        b1, b2 = st.columns(2)
        if b1.button("💾 Zapisz zmiany", key=f"{k}_save", type="primary", width="stretch"):
            with guard():
                GlyphCaptureService(ctx).edit(glyph.id, char=(new_char or "").strip() or glyph.char,
                                              baseline=baseline, x_height=x_height, status=state)
                _close_editor(prefix, glyph.id)
                _flash(f"Zapisano zmiany wariantu „{new_char or glyph.char}”.")
                st.rerun()
        if b2.button("Zamknij", key=f"{k}_close", width="stretch"):
            _close_editor(prefix, glyph.id)
            st.rerun()
        sure = st.checkbox("Chcę usunąć ten wariant na stałe", key=f"{k}_sure")
        if st.button("🗑️ Usuń wariant", key=f"{k}_delete", disabled=not sure, width="stretch"):
            with guard():
                ctx.repo.delete_glyph(glyph.id)
                _close_editor(prefix, glyph.id)
                _flash(f"Usunięto wariant „{glyph.char}”.")
                st.rerun()
    with left:
        st.image(glyph_card(alpha, baseline, x_height, EDIT_X_HEIGHT, min_width=240))
        st.caption("Podgląd zmienia się razem z suwakami.")


# ------------------------------------------------------------------ preview


def _preview(ctx: AppContext, profile_id: str, char: str, status: LibraryStatus) -> None:
    from handwriting.generation.service import default_generation_config, ink_to_image
    from handwriting.models.glyph_backend import GlyphBackend
    from handwriting.models.registry import compose_options

    st.subheader("Podgląd w tekście")
    c1, c2 = st.columns([4, 1])
    text = c1.text_input("Tekst podglądu", value=preview_text(char), key=f"gs_preview_{ord(char)}")
    if c2.button("🎲 Inne losowanie", width="stretch"):
        st.session_state["gs_seed"] = int(st.session_state.get("gs_seed", 0)) + 1
    if not text.strip() or len(status.library) == 0:
        return
    with guard():
        config = default_generation_config(ctx)
        backend = GlyphBackend(library=status.library, options=compose_options(config.glyph, config.variation))
        backend.load_model()
        backend.load_writer_profile(profile_id)
        ink = backend.generate_line(text.strip(), seed=int(st.session_state.get("gs_seed", 0)), x_height_px=34)
        image: Image.Image = ink_to_image(ink, config)
        st.image(image)
        if ink.warnings:
            st.caption(" · ".join(ink.warnings[:4]))


# ------------------------------------------------------------------ page


def render(ctx: AppContext) -> None:
    _styles(bool(st.session_state.get("gs_focus", False)))
    st.title("Pisz litery")
    st.caption("Rysuj litery rysikiem (np. Apple Pencil), palcem albo myszką. Kolejka podsuwa brakujące znaki; "
               "każdy znak napisz 2–3 razy, wtedy notatki nie wyglądają jak czcionka. Zmiany działają od razu.")
    profile = require_profile(ctx)
    if profile is None:
        return
    flash = st.session_state.pop(FLASH, None)
    if flash:
        st.success(flash)
    status = library_status(ctx, profile.id)
    needs = glyph_needs(status.usable, DEFAULT_CATEGORIES)
    m = st.columns(4)
    m[0].metric("Warianty w użyciu", sum(status.usable.values()))
    m[1].metric("Znaki z glifami", len(status.usable))
    m[2].metric("Do uzupełnienia", len(needs),
                help="Litery, cyfry i interpunkcja bez wariantu albo z mniejszą liczbą wariantów niż zalecana.")
    m[3].metric("Pominięte (odstające)", len(status.skipped),
                help="Warianty zbyt różne od reszty (wielkość, grubość) — notatka ich nie używa.")

    char = _choose_char(ctx, profile.id, status)
    if not char:
        return
    _capture(ctx, profile.id, char, status)
    st.divider()
    variants_panel(ctx, profile.id, char, status)
    st.divider()
    _preview(ctx, profile.id, char, status)
