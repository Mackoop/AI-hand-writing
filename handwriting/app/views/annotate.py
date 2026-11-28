"""Building blocks of the data screens: line review and editor, letter list, coverage, worksheet, export."""

from __future__ import annotations

import logging
import time
import zlib

import numpy as np
import streamlit as st

from handwriting.app.common import guard
from handwriting.core.context import AppContext
from handwriting.core.errors import HandwritingError, TranscriptionError
from handwriting.data.repository import Sample, SampleFilter
from handwriting.utils.images import alpha_preview, load_gray
from handwriting.utils.text import split_words

log = logging.getLogger(__name__)

STATUS = {"pending": "⏳ do sprawdzenia", "approved": "✅ zatwierdzona", "rejected": "❌ odrzucona"}
IDX_KEY = "ann_index"
EDITOR_FLASH = "ann_flash_editor"
QUICK_FLASH = "ann_flash_quick"
MAX_CUT_OPTIONS = 60
_BOX_COLORS = ((214, 39, 40), (31, 119, 180))
SPLIT_LABELS = {"math": "∑ matematyka", "empty": "brak tekstu", "mismatch": "❌ liczba słów się nie zgadza",
                "uncertain": "⚠️ podział niepewny — sprawdź ramki", "ok": "✅ podział pewny"}


def _flash(key: str, kind: str, text: str) -> None:
    """Message shown after the next rerun (actions end with st.rerun())."""
    st.session_state[key] = (kind, text)


def _show_flash(key: str) -> None:
    kind, text = st.session_state.pop(key, (None, None))
    if text:
        getattr(st, kind)(text)


def _image_width(image: np.ndarray) -> str:
    return "stretch" if image.shape[1] > 700 else "content"


def _word_overlay(image: np.ndarray, words=None, gaps: list[tuple[int, int]] | None = None,
                  chosen: set[int] | None = None) -> np.ndarray:
    """Line image with a label band on top: word boxes with their text, or numbered candidate cuts."""
    from PIL import Image, ImageDraw

    from handwriting.generation.font_fallback import _font, find_font

    h, w = image.shape
    size = max(14, min(40, w // 70))  # line crops are ~2000 px wide and shown scaled to the page width
    band = int(size * 1.6)
    canvas = Image.new("RGB", (w, h + band), "white")
    canvas.paste(Image.fromarray(image).convert("RGB"), (0, band))
    draw = ImageDraw.Draw(canvas, "RGBA")
    font_path = find_font()
    for i, (start, end) in enumerate(gaps or []):
        if end <= start:
            continue
        on = i in (chosen or set())
        draw.rectangle([start, band, end - 1, band + h - 1], fill=(220, 30, 30, 120) if on else (110, 110, 110, 45))
        draw.text(((start + end) / 2, band / 2), str(i + 1), fill=(200, 20, 20) if on else (100, 100, 100),
                  font=_font(font_path, size if on else int(size * 0.8)), anchor="mm")
    for i, word in enumerate(words or []):
        x, y, bw, bh = word.bbox
        color = _BOX_COLORS[i % 2]
        draw.rectangle([x, band + y, x + bw - 1, band + y + bh - 1], outline=color, width=max(2, size // 10))
        label = word.transcription or "?"
        font = _font(font_path, size)
        length = font.getlength(label)
        if length > bw:
            font = _font(font_path, max(8, int(size * bw / length)))
        draw.text((x + bw / 2, band / 2), label, fill=color, font=font, anchor="mm")
    return np.asarray(canvas)


def _line_preview(ctx: AppContext, sample: Sample, image: np.ndarray) -> np.ndarray:
    words = ctx.repo.list_words_for_sample(sample.id) if sample.content_type == "text" else []
    return _word_overlay(image, words) if words else image


def _split_state(ctx: AppContext, sample: Sample) -> str:
    """``math`` / ``empty`` / ``mismatch`` / ``uncertain`` / ``ok`` for a line's word split."""
    if sample.content_type != "text":
        return "math"
    if not sample.transcription.strip():
        return "empty"
    words = ctx.repo.list_words_for_sample(sample.id)
    if len(words) != len(split_words(sample.transcription)):
        return "mismatch"
    return "uncertain" if any(w.status == "uncertain" for w in words) else "ok"


# ----------------------------------------------------------------------------- sample editor
def _filter_widgets() -> SampleFilter:
    c1, c2, c3, c4 = st.columns(4)
    status = c1.selectbox("Status", ["unapproved", "all", "pending", "approved", "rejected"],
                          format_func=lambda s: {"unapproved": "niezatwierdzone", "all": "wszystkie",
                                                 "pending": "do sprawdzenia", "approved": "zatwierdzone",
                                                 "rejected": "odrzucone"}[s], key="ann_status")
    content = c2.selectbox("Typ", ["all", "text", "math"], key="ann_type",
                           format_func=lambda t: {"all": "tekst i matematyka", "text": "tekst", "math": "matematyka"}[t])
    missing = c3.checkbox("Tylko bez transkrypcji", key="ann_missing")
    problem = c4.checkbox("Tylko problematyczne znaki", key="ann_problem",
                          help="Znaki spoza obsługiwanego alfabetu lub oznaczone jako niepewne (?, [?]).")
    return SampleFilter(status=status, content_type=None if content == "all" else content,
                        missing_transcription=missing, problem_chars=problem)


def _goto_after(samples, index: int, ctx: AppContext, profile_id: str, flt: SampleFilter) -> None:
    """Move to the sample that followed the current one (filters may hide the current one)."""
    next_id = samples[index + 1].id if index + 1 < len(samples) else None
    fresh = ctx.repo.list_samples(profile_id, flt)
    ids = [s.id for s in fresh]
    if next_id in ids:
        st.session_state[IDX_KEY] = ids.index(next_id)
    else:
        st.session_state[IDX_KEY] = min(index, max(0, len(ids) - 1))


def _word_split(ctx: AppContext, prep, sample: Sample, image: np.ndarray) -> None:
    """Word split status of a line and manual correction of the cut places."""
    if sample.content_type != "text":
        return
    state = _split_state(ctx, sample)
    if state == "empty":
        st.caption("Podział na słowa pojawi się po wpisaniu albo rozpoznaniu transkrypcji.")
        return
    words = ctx.repo.list_words_for_sample(sample.id)
    expected = len(split_words(sample.transcription))
    if state == "mismatch":
        st.warning(f"Wycięto {len(words)} słów, a transkrypcja ma {expected}. Zaznacz poniżej {expected - 1} "
                   "miejsc cięcia albo popraw transkrypcję (słowa oddzielone spacjami). Do tego czasu słowa tej "
                   "linii nie są używane.")
    elif state == "uncertain" and sample.status == "approved":
        st.warning("Linia jest zatwierdzona, ale jej podział na słowa nie — słowa tej linii nie są używane. "
                   "Sprawdź ramki na obrazku.")
        if st.button("Podział jest poprawny — zatwierdź słowa", key=f"words_ok_{sample.id}"):
            with guard():
                prep.approve_word_split(sample.id)
                _flash(EDITOR_FLASH, "success", "Zatwierdzono podział na słowa.")
                st.rerun()
    elif state == "uncertain":
        st.info("Podział na słowa jest niepewny — sprawdź ramki na obrazku. „Zatwierdź i dalej” zatwierdzi linię "
                "razem z tym podziałem.")
    with st.expander("Popraw podział na słowa", expanded=state == "mismatch"):
        gaps, current = prep.word_boundaries(sample)
        if not gaps:
            st.caption("Na tej linii nie ma pustych kolumn między literami — nie da się jej pociąć na słowa. "
                       "Użyj „Podziel fragment” poniżej.")
            return
        options = [i for i, (a, b) in enumerate(gaps) if b - a >= 2 or i in current]
        if len(options) > MAX_CUT_OPTIONS:  # print-like writing: keep the widest gaps (and the current cuts)
            widest = sorted(options, key=lambda i: gaps[i][0] - gaps[i][1])[:MAX_CUT_OPTIONS]
            options = sorted(set(widest) | set(current))
        chosen = st.pills("Miejsca cięcia — kliknij numery przerw między słowami", options, selection_mode="multi",
                          default=[i for i in current if i in options], format_func=lambda i: str(i + 1),
                          key=f"cuts_{sample.id}_{'-'.join(map(str, current))}")
        shown = [gaps[i] if i in options else (0, 0) for i in range(len(gaps))]
        st.image(_word_overlay(image, gaps=shown, chosen=set(chosen)), width=_image_width(image))
        need = expected - 1
        st.caption(f"Zaznaczono {len(chosen)} z {need} potrzebnych przerw (transkrypcja ma {expected} słów).")
        if st.button("Zapisz podział", key=f"save_cuts_{sample.id}", type="primary", disabled=len(chosen) != need):
            with guard():
                prep.set_word_boundaries(sample.id, chosen)
                _flash(EDITOR_FLASH, "success", "Zapisano podział na słowa.")
                st.rerun()


def _split_merge_delete(ctx: AppContext, prep, sample, image: np.ndarray) -> None:
    h, w = image.shape
    with st.expander("Podziel fragment"):
        orientation = st.radio("Kierunek cięcia", ["vertical", "horizontal"], horizontal=True, key=f"so_{sample.id}",
                               format_func=lambda o: {"vertical": "pionowo (lewa | prawa część)",
                                                      "horizontal": "poziomo (dwie sklejone linie)"}[o])
        limit = w if orientation == "vertical" else h
        position = st.slider("Miejsce cięcia (px)", 2, max(3, limit - 2), max(2, limit // 2), key=f"sp_{sample.id}")
        preview = np.stack([image] * 3, axis=-1).copy()
        if orientation == "vertical":
            preview[:, max(0, position - 1): position + 1] = (220, 30, 30)
        else:
            preview[max(0, position - 1): position + 1, :] = (220, 30, 30)
        st.image(preview, width="stretch" if w > 600 else "content")
        words = split_words(sample.transcription)
        guess = max(0, min(len(words), round(len(words) * position / max(limit, 1))))
        c1, c2 = st.columns(2)
        first = c1.text_input("Transkrypcja części 1", " ".join(words[:guess]) if orientation == "vertical"
                              else sample.transcription, key=f"st1_{sample.id}")
        second = c2.text_input("Transkrypcja części 2", " ".join(words[guess:]) if orientation == "vertical" else "",
                               key=f"st2_{sample.id}")
        if st.button("Podziel", key=f"split_{sample.id}"):
            with guard():
                prep.split_sample(sample.id, int(position), orientation, (first, second))
                st.rerun()
    if sample.page_id:
        others = [s for s in ctx.repo.list_samples(sample.profile_id, SampleFilter(page_id=sample.page_id))
                  if s.id != sample.id]
        with st.expander("Połącz z innymi fragmentami tej strony"):
            chosen = st.multiselect("Fragmenty do połączenia", [s.id for s in others], key=f"mg_{sample.id}",
                                    format_func=lambda i: next(f"linia {s.line_index + 1}: {s.transcription or '(brak)'}"
                                                               for s in others if s.id == i))
            if st.button("Połącz", key=f"merge_{sample.id}", disabled=not chosen):
                with guard():
                    prep.merge_samples([sample.id, *chosen])
                    st.rerun()
    with st.expander("Usuń próbkę"):
        st.caption("Usuwany jest tylko wycinek linii — oryginalny skan strony pozostaje nienaruszony.")
        sure = st.checkbox("Potwierdzam usunięcie", key=f"del_ok_{sample.id}")
        if st.button("Usuń", key=f"del_{sample.id}", disabled=not sure):
            with guard():
                prep.delete_sample(sample.id)
                st.rerun()


def line_editor(ctx: AppContext, profile) -> None:
    from handwriting.data.pipeline import DataPreparation

    prep = DataPreparation(ctx)
    counts = ctx.repo.count_samples(profile.id)
    st.caption(f"Linie: {counts['total']} • zatwierdzone: {counts['approved']} • do sprawdzenia: {counts['pending']} "
               f"• odrzucone: {counts['rejected']} • bez transkrypcji: {counts['missing_transcription']}")
    flt = _filter_widgets()
    samples = ctx.repo.list_samples(profile.id, flt)
    if not samples:
        st.info("Brak próbek spełniających filtr. Zaimportuj notatki lub zmień filtr.")
        return
    index = min(int(st.session_state.get(IDX_KEY, 0)), len(samples) - 1)
    nav = st.columns([1, 1, 2, 3])
    if nav[0].button("◀ Poprzednia", disabled=index == 0):
        st.session_state[IDX_KEY] = index - 1
        st.rerun()
    if nav[1].button("Następna ▶", disabled=index >= len(samples) - 1):
        st.session_state[IDX_KEY] = index + 1
        st.rerun()
    st.session_state["ann_jump"] = index + 1

    def jump() -> None:
        st.session_state[IDX_KEY] = int(st.session_state["ann_jump"]) - 1

    nav[2].number_input("Próbka", 1, len(samples), key="ann_jump", on_change=jump)
    sample = samples[index]
    nav[3].markdown(f"**{index + 1} / {len(samples)}** — {STATUS.get(sample.status, sample.status)}, "
                    f"linia {sample.line_index + 1}, `{sample.id}`")
    _show_flash(EDITOR_FLASH)
    image = prep.sample_image(sample)
    st.image(_line_preview(ctx, sample, image), width=_image_width(image))
    if sample.notes and sample.status != "approved":
        st.caption(f"ℹ️ {sample.notes}")
    if ctx.config.transcription.enabled and st.button(
            "✨ Rozpoznaj tekst (Claude)", key=f"ocr_{sample.id}",
            help="Wysyła obraz tej linii do Claude i wpisuje propozycję transkrypcji (nadpisuje obecną)."):
        with guard(), st.spinner("Claude czyta linię…"):
            from handwriting.data.transcription import SOURCE, ClaudeTranscriber

            result = ClaudeTranscriber(ctx.config.transcription).transcribe(image)
            prep.apply_transcription(sample.id, result, SOURCE)
            for key in (f"tr_{sample.id}", f"ct_{sample.id}"):  # let the form show the new values
                st.session_state.pop(key, None)
            if not result.legible:
                _flash(EDITOR_FLASH, "warning", "Claude nie znalazł tu czytelnego pisma — rozważ odrzucenie linii.")
            st.rerun()

    with st.form(f"edit_{sample.id}"):
        text = st.text_input("Transkrypcja (dokładnie to, co jest napisane; znak nieczytelny: ?)",
                             sample.transcription, key=f"tr_{sample.id}")
        content_type = st.radio("Typ zawartości", ["text", "math"], horizontal=True,
                                index=["text", "math"].index(sample.content_type), key=f"ct_{sample.id}",
                                format_func=lambda t: {"text": "tekst", "math": "matematyka (LaTeX)"}[t])
        b = st.columns(4)
        save = b[0].form_submit_button("Zapisz")
        approve = b[1].form_submit_button("Zatwierdź i dalej ▶", type="primary",
                                          help="Zatwierdza linię razem z podziałem na słowa widocznym na obrazku.")
        reject = b[2].form_submit_button("Odrzuć i dalej ▶")
        pending = b[3].form_submit_button("Oznacz do sprawdzenia")
    if save or approve or reject or pending:
        with guard():
            changed = text != sample.transcription or content_type != sample.content_type
            if changed:
                sample = prep.set_transcription(sample.id, text, content_type)
            if approve and changed and _split_state(ctx, sample) in ("uncertain", "mismatch"):
                # the user has not seen this split yet — show it before approving
                _flash(EDITOR_FLASH, "warning", "Zapisano transkrypcję, ale podział na słowa jest niepewny. Sprawdź "
                                                "ramki na obrazku i kliknij „Zatwierdź i dalej” jeszcze raz.")
                st.rerun()
            if approve:
                if not prep.approve_line(sample.id):
                    _flash(EDITOR_FLASH, "warning", "Poprzednia linia jest zatwierdzona, ale jej liczba wyciętych słów "
                                                    "nie zgadza się z transkrypcją — popraw podział w edytorze.")
            elif reject:
                prep.set_status(sample.id, "rejected")
            elif pending:
                prep.set_status(sample.id, "pending")
            if approve or reject:
                _goto_after(samples, index, ctx, profile.id, flt)
            st.rerun()
    if sample.content_type == "math" and sample.transcription.strip():
        with guard():
            st.latex(sample.transcription)
    _word_split(ctx, prep, sample, image)
    _split_merge_delete(ctx, prep, sample, image)


# ----------------------------------------------------------------------------- quick review
def _open_in_editor(ctx: AppContext, profile_id: str, sample_id: str) -> None:
    """Callback: show the line in the sample editor (filters reset so that it is visible)."""
    st.session_state.update(ann_status="all", ann_type="all", ann_missing=False, ann_problem=False)
    ids = [s.id for s in ctx.repo.list_samples(profile_id, SampleFilter())]
    st.session_state[IDX_KEY] = ids.index(sample_id) if sample_id in ids else 0
    _flash(QUICK_FLASH, "info", "Linia jest otwarta w zakładce „Edytor linii”.")


def _save_quick_text(prep, sample_id: str, key: str) -> None:
    """Callback: transcription edited in the review list (the split is recomputed)."""
    try:
        prep.set_transcription(sample_id, st.session_state[key])
        st.session_state.pop(f"tr_{sample_id}", None)  # the editor form shows the new text too
    except HandwritingError as exc:
        _flash(QUICK_FLASH, "error", exc.message)


def _reject(prep, sample_ids: list[str]) -> None:
    for sample_id in sample_ids:
        prep.set_status(sample_id, "rejected")


def _unapprove(prep, sample_id: str) -> None:
    prep.set_status(sample_id, "pending")


def _recognize(ctx: AppContext, prep, profile) -> None:
    from handwriting.data.transcription import SOURCE, ClaudeTranscriber

    st.subheader("1. Rozpoznaj tekst")
    cfg = ctx.config.transcription
    pending = ctx.repo.list_samples(profile.id, SampleFilter(status="pending", missing_transcription=True))
    illegible = [s for s in pending if s.notes.startswith(f"{SOURCE}: nieczytelne")]
    todo = [s for s in pending if not s.notes.startswith(f"{SOURCE}: nieczytelne")]
    if illegible:
        c1, c2 = st.columns([3, 1])
        c1.warning(f"{len(illegible)} fragmentów Claude uznał za nieczytelne albo niebędące pojedynczą linią "
                   "(rysunki, skreślenia, kartka w kratkę, źle wycięta cała strona). Zwykle warto je odrzucić; "
                   "przejrzysz je w „Edytorze linii” (filtr „tylko bez transkrypcji”).")
        c2.button(f"Odrzuć te linie ({len(illegible)})", key="reject_illegible", on_click=_reject,
                  args=(prep, [s.id for s in illegible]))
    if not todo:
        st.success("Wszystkie linie do sprawdzenia mają już transkrypcję.")
        return
    if not cfg.enabled:
        st.info(f"{len(todo)} linii nie ma transkrypcji. Przepisz je w „Edytorze linii” albo włącz automatyczne "
                "rozpoznawanie w „Ustawienia → Rozpoznawanie pisma (Claude)”.")
        return
    pages = {p.id: p for p in ctx.repo.list_pages(profile.id)}
    sources = {f.id: f.original_name for f in ctx.repo.list_source_files(profile.id)}
    counts: dict[str | None, int] = {}
    for s in todo:
        counts[s.page_id] = counts.get(s.page_id, 0) + 1

    def scope_label(page_id: str | None) -> str:
        if page_id == "__all__":
            return f"wszystkie linie bez transkrypcji ({len(todo)})"
        page = pages.get(page_id or "")
        name = f"{sources.get(page.source_file_id, '?')}, strona {page.page_index + 1}" if page else "bez strony"
        return f"{name} ({counts[page_id]})"

    scope = st.selectbox("Zakres", ["__all__", *counts], format_func=scope_label, key="ocr_scope")
    batch = todo if scope == "__all__" else [s for s in todo if s.page_id == scope]
    st.caption(f"Obrazy {len(batch)} linii zostaną wysłane do API Anthropic (model {cfg.model}). Tekst zapisze się "
               "jako propozycja — zatwierdzasz go niżej.")
    if st.button(f"✨ Rozpoznaj tekst ({len(batch)} linii)", type="primary", key="ocr_batch"):
        with guard():
            transcriber = ClaudeTranscriber(cfg)
            items = [(s.id, prep.sample_image(s)) for s in batch]
            bar = st.progress(0.0, text=f"Claude czyta linie… 0/{len(items)}")
            done = legible = failed = 0
            problems: list[str] = []
            for sample_id, result in transcriber.transcribe_many(items):
                done += 1
                if isinstance(result, TranscriptionError):
                    failed += 1
                    if result.message not in problems:
                        problems.append(result.message)
                    log.warning("Nie rozpoznano linii %s: %s", sample_id, result.message)
                else:
                    prep.apply_transcription(sample_id, result, SOURCE)
                    st.session_state.pop(f"tr_{sample_id}", None)
                    legible += result.legible
                bar.progress(done / len(items), text=f"Claude czyta linie… {done}/{len(items)}")
            bar.empty()
            text = f"Rozpoznano {legible} linii, bez czytelnego pisma: {done - legible - failed}."
            if failed:
                text += (f" Błędy: {failed} — kliknij przycisk jeszcze raz, żeby ponowić te linie. "
                         f"Komunikat: {problems[0]}")
            _flash(QUICK_FLASH, "warning" if failed else "success", text)
            st.rerun()


def _review(ctx: AppContext, prep, profile) -> None:
    st.subheader("2. Sprawdź i zatwierdź")
    c1, c2 = st.columns([3, 1])
    mode = c1.radio("Pokaż", ["todo", "approved"], horizontal=True, key="quick_mode",
                    format_func=lambda m: {"todo": "do zatwierdzenia", "approved": "zatwierdzone — przegląd"}[m])
    size = c2.selectbox("Na stronie", [10, 25, 50], key="quick_page_size")
    if mode == "approved":
        _review_approved(ctx, prep, profile, size)
        return
    pending = [s for s in ctx.repo.list_samples(profile.id, SampleFilter(status="pending"))
               if s.transcription.strip()]
    approved = [s for s in ctx.repo.list_samples(profile.id, SampleFilter(status="approved", content_type="text"))
                if _split_state(ctx, s) in ("uncertain", "mismatch")]
    rows = pending + approved
    if not rows:
        st.success("Nie ma linii do zatwierdzenia.")
        return
    st.markdown("Porównaj tekst nad ramkami z pismem: każda ramka to jedno słowo z "
                "podpisem nad nią. Brakujące albo nadmiarowe słowo przesuwa wszystkie podpisy — popraw wtedy tekst "
                "w polu pod obrazkiem (Enter zapisuje i tnie linię od nowa). Odznacz linie z błędami i zatwierdź "
                "resztę jednym kliknięciem.")
    st.caption(f"Do zatwierdzenia: {len(pending)} linii" + (f" + {len(approved)} zatwierdzonych z niepotwierdzonym "
                                                           "podziałem na słowa" if approved else ""))
    selected: list[str] = []
    for sample in rows[:size]:
        state = _split_state(ctx, sample)
        with st.container(border=True):
            with guard():
                image = prep.sample_image(sample)
                st.image(_line_preview(ctx, sample, image), width=_image_width(image))
            t, info, ok, rej = st.columns([6, 2, 1, 1], vertical_alignment="center")
            # keys follow the saved text/state, so the widgets show fresh values after edits made elsewhere
            text_key = f"qt_{sample.id}_{zlib.crc32(sample.transcription.encode()):x}"
            t.text_input("Transkrypcja", sample.transcription, key=text_key, label_visibility="collapsed",
                         on_change=_save_quick_text, args=(prep, sample.id, text_key))
            note = " • zatwierdzona" if sample.status == "approved" else (" • propozycja Claude"
                                                                          if sample.notes.startswith("Claude") else "")
            info.caption(SPLIT_LABELS[state] + note)
            if state == "mismatch":
                info.button("Popraw ✎", key=f"qfix_{sample.id}", on_click=_open_in_editor,
                            args=(ctx, profile.id, sample.id))
            checked = ok.checkbox("OK", value=state != "mismatch", key=f"qok_{sample.id}_{state}",
                                  disabled=state == "mismatch")
            if checked and state != "mismatch":
                selected.append(sample.id)
            rej.button("Odrzuć", key=f"qrej_{sample.id}", on_click=_reject, args=(prep, [sample.id]))
    if len(rows) > size:
        st.caption(f"Pokazano {size} z {len(rows)} — po zatwierdzeniu pojawią się kolejne.")
    if st.button(f"✅ Zatwierdź zaznaczone ({len(selected)})", type="primary", disabled=not selected,
                 key="quick_approve"):
        with guard():
            skipped = sum(not prep.approve_line(sample_id) for sample_id in selected)
            text = f"Zatwierdzono {len(selected)} linii razem z podziałem na słowa."
            if skipped:
                text += f" W {skipped} liniach liczba słów przestała się zgadzać — popraw je w edytorze linii."
            _flash(QUICK_FLASH, "success", text)
            st.rerun()


def _review_approved(ctx: AppContext, prep, profile, size: int) -> None:
    """Approved lines with their word boxes — to catch transcriptions that do not match the ink."""
    rows = ctx.repo.list_samples(profile.id, SampleFilter(status="approved"))
    if not rows:
        st.info("Nie ma jeszcze zatwierdzonych linii.")
        return
    st.markdown("Z zatwierdzonych linii wytniesz litery (Biblioteka liter → „Wytnij znaki z zatwierdzonych "
                "linii”). Sprawdź, czy podpis nad każdą ramką to słowo w tej ramce — "
                "np. słowo dopisane na kartce, a pominięte w transkrypcji, przesuwa wszystkie podpisy. Poprawiony "
                "tekst zapisuje się po Enter; jeśli nowy podział będzie niepewny, linia wróci do „do zatwierdzenia”.")
    pages = max(1, -(-len(rows) // size))
    page = st.number_input(f"Strona listy (z {pages})", 1, pages, key="quick_approved_page") if pages > 1 else 1
    for sample in rows[(page - 1) * size: page * size]:
        state = _split_state(ctx, sample)
        with st.container(border=True):
            with guard():
                image = prep.sample_image(sample)
                st.image(_line_preview(ctx, sample, image), width=_image_width(image))
            t, info, undo = st.columns([6, 2, 2], vertical_alignment="center")
            text_key = f"qa_{sample.id}_{zlib.crc32(sample.transcription.encode()):x}"
            t.text_input("Transkrypcja", sample.transcription, key=text_key, label_visibility="collapsed",
                         on_change=_save_quick_text, args=(prep, sample.id, text_key))
            info.caption(SPLIT_LABELS[state])
            undo.button("Cofnij zatwierdzenie", key=f"qundo_{sample.id}", on_click=_unapprove, args=(prep, sample.id))


def quick_review(ctx: AppContext, profile) -> None:
    from handwriting.data.pipeline import DataPreparation

    prep = DataPreparation(ctx)
    _show_flash(QUICK_FLASH)
    _recognize(ctx, prep, profile)
    st.divider()
    _review(ctx, prep, profile)


# ----------------------------------------------------------------------------- glyphs
def _glyph_image(ctx: AppContext, glyph) -> np.ndarray:
    return np.asarray(alpha_preview(load_gray(ctx.workspace.abs(glyph.image_path)), color=(25, 25, 25)))


def glyph_list(ctx: AppContext, profile) -> None:
    from handwriting.data.pipeline import DataPreparation

    prep = DataPreparation(ctx)
    approved = ctx.repo.glyph_counts(profile.id)
    pending = ctx.repo.list_glyphs(profile.id, status="pending")
    st.caption(f"Zatwierdzone glify: {sum(approved.values())} ({len(approved)} znaków) • do sprawdzenia: {len(pending)}")
    st.markdown("Z tych liter składane są notatki i wzory. Źródła: ekran „Pisz litery”, arkusz do druku, "
                "wycinanie ze skanów notatek (linie pisane literami drukowanymi).")
    st.info("Nowe warianty najwygodniej dopisać na ekranie **„Pisz litery”** (rysik, palec lub myszka) — tam jest też kolejka "
            "brakujących znaków i podgląd w tekście.")
    if st.button("Wytnij znaki z zatwierdzonych linii"):
        with guard():
            stats = prep.extract_glyphs_from_samples(profile.id)
            st.success(f"Nowe kandydaty: {stats['glyphs']} z {stats['extracted_lines']} linii "
                       f"(pominięto {stats['skipped']} linii — pismo łączone lub niezgodna liczba znaków).")
            st.rerun()

    if pending:
        st.subheader("Do sprawdzenia")
        page_size = 40
        shown = pending[:page_size]
        cols = st.columns(8)
        chosen: list[str] = []
        for i, glyph in enumerate(shown):
            with cols[i % 8]:
                with guard():
                    st.image(_glyph_image(ctx, glyph), width=60)
                if st.checkbox(f"„{glyph.char}”", value=True, key=f"gp_{glyph.id}"):
                    chosen.append(glyph.id)
        c1, c2 = st.columns(2)
        if c1.button(f"Zatwierdź zaznaczone ({len(chosen)})", type="primary", disabled=not chosen):
            for gid in chosen:
                ctx.repo.update_glyph(gid, status="approved")
            st.rerun()
        if c2.button(f"Odrzuć zaznaczone ({len(chosen)})", disabled=not chosen):
            for gid in chosen:
                ctx.repo.update_glyph(gid, status="rejected")
            st.rerun()
        if len(pending) > page_size:
            st.caption(f"Pokazano {page_size} z {len(pending)}.")

    st.subheader("Przeglądaj i edytuj bibliotekę")
    all_counts: dict[str, int] = {}
    for state in ("approved", "pending", "rejected"):
        for ch, n in ctx.repo.glyph_counts(profile.id, status=state).items():
            all_counts[ch] = all_counts.get(ch, 0) + n
    if all_counts:
        from handwriting.app.views.glyph_studio import library_status, variants_panel

        status = library_status(ctx, profile.id)
        char = st.selectbox("Znak", sorted(all_counts), key="ann_glyph_char",
                            format_func=lambda c: f"{c}  ({status.usable.get(c, 0)} w użyciu / {all_counts[c]})")
        variants_panel(ctx, profile.id, char, status, prefix="ann_g")
    else:
        st.info("Biblioteka jest pusta.")

    with st.expander("Dodaj znak ręcznie (obrazek jednego znaku)"):
        upload = st.file_uploader("Obraz znaku (ciemny tusz na jasnym tle)", type=["png", "jpg", "jpeg"], key="glyph_up")
        char = st.text_input("Znak", max_chars=1, key="glyph_char")
        if st.button("Dodaj do biblioteki", disabled=not (upload and char)):
            with guard():
                from io import BytesIO

                from PIL import Image

                gray = np.asarray(Image.open(BytesIO(upload.getvalue())).convert("L"))
                prep.add_glyph_from_image(profile.id, char, gray)
                st.success(f"Dodano „{char}”.")


# ----------------------------------------------------------------------------- coverage
def coverage_report(ctx: AppContext, profile) -> None:
    from handwriting.data.coverage import analyze_coverage

    rare = st.slider("Próg „rzadkiego” znaku (wystąpienia)", 1, 10, 3)
    report = analyze_coverage(ctx.repo, profile.id, rare_threshold=rare)
    st.metric("Pokrycie alfabetu (zatwierdzone próbki + glify)", f"{report.overall_percent():.0f}%")
    cols = st.columns(3)
    for i, cat in enumerate(report.categories):
        with cols[i % 3]:
            st.progress(cat.percent() / 100, text=f"{cat.label}: {cat.percent():.0f}%")
    missing = report.missing()
    if missing:
        st.warning("Brakujące znaki: " + " ".join(missing))
    if report.rare():
        st.info("Rzadkie znaki: " + " ".join(report.rare()))
    glyph_missing = [c for c in report.glyph_missing() if c.isalnum()]
    if glyph_missing:
        st.caption("Bez glifów (tryb glifowy i wzory użyją czcionki zastępczej lub złożenia z ostrzeżeniem): "
                   + " ".join(glyph_missing))
    st.dataframe(report.rows(), hide_index=True, height=360)
    st.caption("Uzupełnij braki: zakładka „Arkusz do wypełnienia” z opcją „tylko brakujące znaki”.")


# ----------------------------------------------------------------------------- worksheet
def sheet_form(ctx: AppContext, profile) -> None:
    from handwriting.data.template_sheet import SheetOptions, create_sheet

    st.markdown("Arkusz PDF z polami na znaki (litery polskie, cyfry, interpunkcja, symbole matematyczne, greckie), "
                "słowa, zdania i wzory. **Drukuj w skali 100%**, pisz w polach, zeskanuj (300 dpi) lub sfotografuj "
                "i zaimportuj — arkusz jest rozpoznawany po znacznikach i kodzie strony.")
    with st.form("sheet_form"):
        c1, c2, c3 = st.columns(3)
        lower = c1.number_input("Warianty małych liter", 1, 6, 3)
        upper = c1.number_input("Warianty wielkich liter", 1, 6, 2)
        digits = c2.number_input("Warianty cyfr", 1, 6, 3)
        other = c2.number_input("Warianty pozostałych znaków", 1, 6, 2)
        greek = c3.checkbox("Litery greckie", True)
        math = c3.checkbox("Symbole i wzory matematyczne", True)
        only_missing = c3.checkbox("Tylko brakujące znaki (wg biblioteki glifów)")
        max_pages = st.number_input("Maksymalna liczba stron (0 = bez limitu)", 0, 20, 0)
        submitted = st.form_submit_button("Generuj arkusz PDF", type="primary")
    if submitted:
        with guard():
            options = SheetOptions(variants_lower=int(lower), variants_upper=int(upper), variants_digits=int(digits),
                                   variants_other=int(other), include_greek=greek, include_math=math,
                                   max_pages=int(max_pages) or None)
            if only_missing:
                options.existing_counts = ctx.repo.glyph_counts(profile.id)
            path = ctx.workspace.sheets_dir / f"arkusz_{profile.id}_{time.strftime('%Y%m%d_%H%M%S')}.pdf"
            path.parent.mkdir(parents=True, exist_ok=True)
            layout, data = create_sheet(ctx.db, options, profile.id, profile.name, path)
            st.session_state["sheet_pdf"] = (path.name, data, len(layout["pages"]))
    if "sheet_pdf" in st.session_state:
        name, data, pages = st.session_state["sheet_pdf"]
        st.success(f"Arkusz gotowy: {pages} stron.")
        st.download_button("Pobierz arkusz PDF", data, file_name=name, mime="application/pdf")


# ----------------------------------------------------------------------------- export
def export_data(ctx: AppContext, profile) -> None:
    from handwriting.data.pipeline import DataPreparation

    st.markdown("Eksport próbek do JSONL (jeden rekord na linię): `sample_id, writer_id, source_page_id, image_path, "
                "transcription, content_type, approved`. Ścieżki obrazów są względne względem pliku JSONL.")
    only_approved = st.checkbox("Tylko zatwierdzone", True)
    include_words = st.checkbox("Dołącz podział na słowa")
    if st.button("Eksportuj JSONL"):
        with guard():
            path = ctx.workspace.profile_outputs_dir(profile.id) / f"dataset_{profile.id}.jsonl"
            count = DataPreparation(ctx).export_jsonl(profile.id, path, only_approved, include_words)
            st.success(f"Zapisano {count} rekordów: {path}")
            st.download_button("Pobierz JSONL", path.read_bytes(), file_name=path.name, mime="application/jsonl")
