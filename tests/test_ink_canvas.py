"""Regression checks for the latency-sensitive iPad ink component."""

from __future__ import annotations

from pathlib import Path

COMPONENT = (
    Path(__file__).parents[1]
    / "handwriting"
    / "app"
    / "components"
    / "ink_canvas"
    / "index.html"
)


def test_ipad_ink_is_batched_on_animation_frames() -> None:
    source = COMPONENT.read_text(encoding="utf-8")

    assert "requestAnimationFrame(renderFrame)" in source
    assert "getCoalescedEvents?.()" in source
    assert "samples.length>0?samples:[event]" in source

    pointer_move = source.split("canvas.addEventListener('pointermove'", 1)[1].split(
        "const finish", 1
    )[0]
    assert "appendSamples(event)" in pointer_move
    assert "drawInk(" not in pointer_move


def test_ipad_ink_blocks_safari_gestures_with_non_passive_listeners() -> None:
    source = COMPONENT.read_text(encoding="utf-8")

    for event_name in ("touchstart", "touchmove", "selectstart", "contextmenu", "dragstart"):
        assert f"'{event_name}'" in source
    assert "canvas.addEventListener(type,preventDrawingDefault,{passive:false})" in source


def test_pencil_only_defaults_to_touch_screens_and_survives_prompt_changes() -> None:
    source = COMPONENT.read_text(encoding="utf-8")

    assert 'id="pencilOnly" type="checkbox">' in source  # a mouse must be able to draw by default
    assert "matchMedia('(pointer: coarse)')" in source  # stylus-only by default on an iPad
    assert "localStorage.getItem(pencilOnlyStorageKey)" in source
    assert "localStorage.setItem(pencilOnlyStorageKey,String(pencilOnly.checked))" in source


def test_writing_guides_are_drawn_but_kept_out_of_saved_image() -> None:
    source = COMPONENT.read_text(encoding="utf-8")

    paper = source.split("function paper()", 1)[1].split("function drawInk", 1)[0]
    for guide in ("row.cap", "row.xLine", "row.baseline", "row.descender"):
        assert f"guideLine({guide}," in paper

    save = source.split("save.onclick", 1)[1]
    assert "image:inkOnlyImage()" in save
    assert "canvas.toDataURL" not in save
    ink_only = source.split("function inkOnlyImage()", 1)[1].split("function redraw", 1)[0]
    assert "paper()" not in ink_only
