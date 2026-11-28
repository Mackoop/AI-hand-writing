"""Import, preprocessing, segmentation, annotation and dataset export tests."""

from __future__ import annotations

import base64
import io
import json
from types import SimpleNamespace

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw

from handwriting.core.config import DataConfig, PreprocessSettings, TranscriptionConfig
from handwriting.core.errors import DataImportError, SegmentationError, TranscriptionError
from handwriting.data.coverage import analyze_coverage, count_latex_chars
from handwriting.data.glyph_extraction import extract_glyphs_from_line, glyph_from_image
from handwriting.data.guided_capture import GuidedCaptureService, choose_next_prompt, collection_progress
from handwriting.data.importer import collect_inputs, validate_file
from handwriting.data.pipeline import DataPreparation
from handwriting.data.preprocessing import estimate_skew, preprocess_page, remove_ruled_lines
from handwriting.data.repository import SampleFilter
from handwriting.data.segmentation import segment_lines, segment_words
from handwriting.data.sheet_reader import read_sheet
from handwriting.data.template_sheet import SheetOptions, create_sheet, decode_page_code, encode_page_code, load_layout
from handwriting.data.transcription import SOURCE, ClaudeTranscriber, LineTranscription, fit_for_api
from handwriting.export.pdf import export_pdf
from handwriting.generation.font_fallback import _font, find_font

from .conftest import render_text_page

LINES = ["Ala ma kota i psa", "Zażółć gęślą jaźń 123", "Notatki z wykładu", "Granica funkcji istnieje."]


def _write_pdf(path, images, dpi=150):
    export_pdf(images, path, dpi)


@pytest.fixture()
def prep(ctx):
    return DataPreparation(ctx)


def test_validate_file_rejects_bad_input(tmp_path):
    fake = tmp_path / "fake.png"
    fake.write_bytes(b"this is not a png")
    with pytest.raises(DataImportError):
        validate_file(fake)
    with pytest.raises(DataImportError):
        validate_file(tmp_path / "doc.docx")
    empty = tmp_path / "empty.jpg"
    empty.write_bytes(b"")
    with pytest.raises(DataImportError):
        validate_file(empty)


def test_import_png_jpg_pdf_and_folder(ctx, prep, profile, tmp_path):
    page = render_text_page(LINES)
    png, jpg, pdf = tmp_path / "in" / "a.png", tmp_path / "in" / "sub" / "b.jpg", tmp_path / "in" / "c.pdf"
    png.parent.mkdir()
    jpg.parent.mkdir()
    page.save(png)
    page.convert("RGB").save(jpg, quality=92)
    _write_pdf(pdf, [page, render_text_page(LINES[:2], seed=3)])
    assert len(collect_inputs([tmp_path / "in"])) == 3
    results = prep.import_paths(profile.id, [tmp_path / "in"])
    assert [r.skipped for r in results] == [False, False, False]
    pages = ctx.repo.list_pages(profile.id)
    assert len(pages) == 4  # png + jpg + 2 pdf pages
    # originals preserved byte-for-byte
    raw_files = sorted(p.name for p in ctx.workspace.profile_paths(profile.id).raw.iterdir())
    assert any(n.endswith("a.png") for n in raw_files) and any(n.endswith("c.pdf") for n in raw_files)
    stored_png = next(ctx.workspace.profile_paths(profile.id).raw.glob("*_a.png"))
    assert stored_png.read_bytes() == png.read_bytes()
    # duplicates are skipped
    again = prep.import_paths(profile.id, [png])
    assert again[0].skipped


def test_preprocessing_deskew_and_text_area():
    img = np.asarray(render_text_page(LINES, rotation_deg=3.0))
    assert abs(estimate_skew(img) - 3.0) < 0.4
    result = preprocess_page(img, PreprocessSettings())
    assert abs(result.steps["skew_deg"] - 3.0) < 0.4
    x, y, w, h = result.text_bbox
    assert 60 < x < 160 and 60 < y < 160 and w > 300


def test_ruled_line_removal_keeps_short_strokes():
    img = Image.new("L", (1000, 600), 245)
    draw = ImageDraw.Draw(img)
    for y in range(50, 600, 60):
        draw.line([(0, y), (1000, y)], fill=170, width=2)  # notebook lines
    draw.line([(300, 170), (380, 170)], fill=20, width=3)  # fraction bar / minus (short, dark)
    draw.line([(500, 110), (500, 230)], fill=20, width=4)  # vertical stroke crossing a line
    out, count = remove_ruled_lines(np.asarray(img))
    assert count >= 8
    assert out[170, 340] < 100  # fraction bar kept
    assert out[170, 500] < 100 and out[110:230, 500].max() < 120  # stroke kept across the line
    assert out[290, 800] > 200  # paper line removed away from ink


def test_segmentation_finds_lines_and_words():
    result = preprocess_page(np.asarray(render_text_page(LINES)), PreprocessSettings())
    lines = segment_lines(result.image, result.text_bbox)
    assert len(lines) == len(LINES)
    assert lines[0].bbox[1] < lines[1].bbox[1]
    words, confident = segment_words(lines[0].image, len(LINES[0].split()), lines[0].x_height)
    assert len(words) == 5 and confident


def test_prepare_pipeline_and_annotation(ctx, prep, profile, tmp_path):
    render_text_page(LINES).save(tmp_path / "scan.png")
    report = prep.prepare(DataConfig(profile=profile.id, inputs=[str(tmp_path / "scan.png")]))
    assert report.pages and report.pages[0].lines == 4 and report.pages[0].error is None
    samples = ctx.repo.list_samples(profile.id)
    assert len(samples) == 4 and all(s.status == "pending" for s in samples)
    # transcription save/read + words
    s0 = prep.set_transcription(samples[0].id, "  Ala ma  kota i psa ")
    assert ctx.repo.get_sample(s0.id).transcription == "Ala ma kota i psa"
    words = ctx.repo.list_words_for_sample(s0.id)
    assert [w.transcription for w in words] == ["Ala", "ma", "kota", "i", "psa"]
    with pytest.raises(SegmentationError):
        prep.set_status(samples[1].id, "approved")  # no transcription
    prep.set_status(s0.id, "approved")
    prep.set_transcription(samples[1].id, "Zażółć gęślą jaźń 123")
    prep.set_content_type(samples[2].id, "math")
    assert ctx.repo.list_samples(profile.id, SampleFilter(content_type="math"))[0].id == samples[2].id
    assert len(ctx.repo.list_samples(profile.id, SampleFilter(missing_transcription=True))) == 2
    assert len(ctx.repo.list_samples(profile.id, SampleFilter(status="unapproved"))) == 3
    prep.set_transcription(samples[3].id, "Granica fu?kcji")
    assert [s.id for s in ctx.repo.list_samples(profile.id, SampleFilter(problem_chars=True))] == [samples[3].id]
    # reprocessing requires confirmation
    with pytest.raises(SegmentationError):
        prep.process_page(report.pages[0].page_id)


def test_split_merge_delete(ctx, prep, profile, tmp_path):
    render_text_page(LINES).save(tmp_path / "scan.png")
    prep.prepare(DataConfig(profile=profile.id, inputs=[str(tmp_path / "scan.png")]))
    s0, s1 = ctx.repo.list_samples(profile.id)[:2]
    prep.set_transcription(s0.id, "Ala ma kota i psa")
    left, right = prep.split_sample(s0.id, ctx.repo.get_sample(s0.id).bbox[2] // 2, "vertical", ("Ala ma", "kota i psa"))
    assert left.bbox[2] + right.bbox[2] == s0.bbox[2]
    merged = prep.merge_samples([left.id, right.id])
    assert merged.transcription == "Ala ma kota i psa"
    assert merged.bbox[2] >= s0.bbox[2] - 2
    image_path = ctx.workspace.abs(merged.image_path)
    prep.delete_sample(merged.id)
    assert not image_path.exists()
    assert len(ctx.repo.list_samples(profile.id)) == 3
    with pytest.raises(SegmentationError):
        prep.split_sample(s1.id, 1, "vertical")


def test_manual_word_boundaries_and_line_approval(ctx, prep, profile, tmp_path):
    render_text_page(LINES).save(tmp_path / "scan.png")
    prep.prepare(DataConfig(profile=profile.id, inputs=[str(tmp_path / "scan.png")]))
    sample = prep.set_transcription(ctx.repo.list_samples(profile.id)[0].id, "Ala ma kota i psa")
    gaps, current = prep.word_boundaries(sample)
    assert len(current) == 4 and len(gaps) > 4  # gaps inside words are candidates too
    # the user picks the cuts by hand ("Ala ma" written without a space)
    sample = prep.set_transcription(sample.id, "Alama kota i psa")
    with pytest.raises(SegmentationError):
        prep.set_word_boundaries(sample.id, current)  # 4 cuts for 4 words
    assert prep.set_word_boundaries(sample.id, current[1:]) == 4
    words = ctx.repo.list_words_for_sample(sample.id)
    assert [w.transcription for w in words] == ["Alama", "kota", "i", "psa"]
    assert all(w.status == "approved" for w in words)
    assert prep.word_boundaries(sample)[1] == current[1:]
    # approving a line approves its split; a count mismatch keeps the words out of training
    other = prep.set_transcription(ctx.repo.list_samples(profile.id)[1].id, "Zażółć gęślą jaźń 123")
    assert prep.approve_line(other.id)
    assert all(w.status == "approved" for w in ctx.repo.list_words_for_sample(other.id))
    third = prep.set_transcription(ctx.repo.list_samples(profile.id)[2].id, " ".join(["x"] * 80))
    assert not prep.word_split_matches(third)  # more words than gaps in the ink
    assert not prep.approve_line(third.id)
    assert ctx.repo.get_sample(third.id).status == "approved"
    assert third.id not in {w.sample_id for w in ctx.repo.list_words(profile.id)}


class _FakeMessages:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def create(self, **params):
        self.calls.append(params)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(stop_reason="end_turn", content=[
            SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=json.dumps(reply))])


def _fake_client(*replies):
    return SimpleNamespace(beta=SimpleNamespace(messages=_FakeMessages(replies)))


def test_claude_transcription_saves_proposals(ctx, prep, profile, tmp_path):
    pytest.importorskip("anthropic")
    render_text_page(LINES).save(tmp_path / "scan.png")
    prep.prepare(DataConfig(profile=profile.id, inputs=[str(tmp_path / "scan.png")]))
    s0, s1 = ctx.repo.list_samples(profile.id)[:2]
    client = _fake_client({"text": "Ala  ma kota i psa", "content_type": "text", "legible": True},
                          {"text": "", "content_type": "text", "legible": False})
    transcriber = ClaudeTranscriber(TranscriptionConfig(enabled=True), client=client)
    first = transcriber.transcribe(prep.sample_image(s0))
    assert first == LineTranscription("Ala ma kota i psa", "text", True)
    call = client.beta.messages.calls[0]
    assert call["model"] == "claude-opus-5" and call["fallbacks"] == "default"
    assert call["messages"][0]["content"][0]["type"] == "image"
    assert call["output_config"]["format"]["schema"]["required"] == ["text", "content_type", "legible"]
    prep.apply_transcription(s0.id, first, SOURCE)
    saved = ctx.repo.get_sample(s0.id)
    assert saved.transcription == "Ala ma kota i psa" and saved.status == "pending"
    assert saved.notes.startswith("Claude") and len(ctx.repo.list_words_for_sample(s0.id)) == 5
    prep.apply_transcription(s1.id, transcriber.transcribe(prep.sample_image(s1)), SOURCE)
    assert ctx.repo.get_sample(s1.id).transcription == "" and "nieczytelne" in ctx.repo.get_sample(s1.id).notes


def test_claude_transcription_stops_on_fatal_error(prep, profile, tmp_path):
    anthropic = pytest.importorskip("anthropic")
    import httpx2

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    auth = anthropic.AuthenticationError("invalid x-api-key", response=httpx2.Response(401, request=request), body=None)
    transcriber = ClaudeTranscriber(TranscriptionConfig(enabled=True, model="claude-sonnet-5", parallel_requests=1),
                                    client=_fake_client(auth, auth, auth))
    image = np.full((60, 200), 255, np.uint8)
    with pytest.raises(TranscriptionError) as err:
        list(transcriber.transcribe_many([("a", image), ("b", image), ("c", image)]))
    assert err.value.fatal and "nieprawidłowy" in err.value.message
    assert len(transcriber.client.beta.messages.calls) < 3  # the remaining lines were not sent


def test_claude_transcription_fits_images_and_skips_bad_lines():
    anthropic = pytest.importorskip("anthropic")
    import httpx2

    assert fit_for_api(np.zeros((200, 5000), np.uint8)).shape == (103, 2576)  # 600 dpi line crop
    tall = fit_for_api(np.zeros((8083, 4424), np.uint8))  # a whole page cut as one "line"
    assert max(tall.shape) <= 2576 and tall.size <= 3_750_000
    small = np.zeros((100, 800), np.uint8)
    assert fit_for_api(small) is small
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    bad = anthropic.BadRequestError("image dimensions exceed max allowed size",
                                    response=httpx2.Response(400, request=request), body=None)
    transcriber = ClaudeTranscriber(TranscriptionConfig(enabled=True, parallel_requests=1), client=_fake_client(
        bad, {"text": "Ala ma kota", "content_type": "text", "legible": True}))
    results = dict(transcriber.transcribe_many([("a", small), ("b", small)]))
    assert isinstance(results["a"], TranscriptionError) and not results["a"].fatal
    assert results["b"].text == "Ala ma kota"


def test_jsonl_export(ctx, prep, profile, tmp_path):
    render_text_page(LINES).save(tmp_path / "scan.png")
    prep.prepare(DataConfig(profile=profile.id, inputs=[str(tmp_path / "scan.png")]))
    s = ctx.repo.list_samples(profile.id)
    prep.set_transcription(s[0].id, "Ala ma kota i psa")
    prep.set_status(s[0].id, "approved")
    prep.set_transcription(s[1].id, r"\frac{x}{2}", content_type="math")
    out = tmp_path / "export" / "dataset.jsonl"
    assert prep.export_jsonl(profile.id, out, include_words=True) == 4
    records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    first = records[0]
    assert set(first) >= {"sample_id", "writer_id", "source_page_id", "image_path", "transcription", "content_type", "approved"}
    assert first["approved"] is True and first["writer_id"] == profile.id
    assert (out.parent / first["image_path"]).exists()
    assert records[1]["content_type"] == "math" and records[1]["transcription"] == "\\frac{x}{2}"
    assert len(first["words"]) == 5
    assert prep.export_jsonl(profile.id, tmp_path / "approved.jsonl", only_approved=True) == 1


def test_coverage_analysis(ctx, prep, profile, tmp_path):
    render_text_page(LINES).save(tmp_path / "scan.png")
    prep.prepare(DataConfig(profile=profile.id, inputs=[str(tmp_path / "scan.png")]))
    s = ctx.repo.list_samples(profile.id)
    prep.set_transcription(s[1].id, "Zażółć gęślą jaźń 123")
    prep.set_status(s[1].id, "approved")
    report = analyze_coverage(ctx.repo, profile.id, rare_threshold=2)
    lower = next(c for c in report.categories if c.key == "lower")
    by_char = {c.char: c for c in lower.chars}
    assert by_char["ż"].in_samples == 1 and by_char["a"].in_samples == 2 and by_char["ą"].in_samples == 1
    assert "b" in report.missing() and "ą" in report.rare()
    assert 0 < report.overall_percent() < 100
    assert count_latex_chars([r"\frac{x+1}{2}"]) == {"x": 1, "+": 1, "1": 1, "2": 1}


def test_guided_capture_creates_training_sample_and_raw_strokes(ctx, profile):
    prompt = choose_next_prompt(ctx, profile.id)
    image = Image.new("L", (900, 260), 255)
    draw = ImageDraw.Draw(image)
    draw.line([(80, 170), (240, 80), (400, 175), (620, 90)], fill=15, width=8)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    payload = {
        "token": "test-token",
        "image": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii"),
        "width": 900, "height": 260, "duration_ms": 1250, "pressure_used": True,
        "strokes": [{"pointer": "pen", "width": 3.5, "points": [
            {"x": 80, "y": 170, "p": 0.3, "t": 0},
            {"x": 240, "y": 80, "p": 0.7, "t": 400},
            {"x": 400, "y": 175, "p": 0.5, "t": 800},
        ]}],
    }
    capture = GuidedCaptureService(ctx).save(profile.id, prompt, payload)
    sample = ctx.repo.get_sample(capture.sample_id)
    assert sample.status == "approved" and sample.origin == "guided_capture"
    assert sample.transcription == prompt.transcription and sample.content_type == prompt.content_type
    assert ctx.workspace.abs(sample.image_path).exists()
    assert capture.ink_path and ctx.workspace.abs(capture.ink_path).exists()
    assert capture.stroke_count == 1 and capture.point_count == 3 and capture.pressure_used
    assert ctx.repo.guided_capture_counts(profile.id)["saved"] == 1
    assert sum(row["saved"] for row in collection_progress(ctx, profile.id)) == 1

    next_prompt = choose_next_prompt(ctx, profile.id)
    GuidedCaptureService(ctx).skip(profile.id, next_prompt)
    assert ctx.repo.guided_capture_counts(profile.id)["skipped"] == 1


def test_worksheet_roundtrip(ctx, prep, profile, tmp_path):
    layout, pdf = create_sheet(ctx.db, SheetOptions(only_chars="aąbc12+α"), profile.id, profile.name,
                               path=tmp_path / "sheet.pdf")
    assert (tmp_path / "sheet.pdf").exists()
    doc = pdfium.PdfDocument(pdf)
    dpi = 200
    img = doc[0].render(scale=dpi / 72, grayscale=True).to_pil().convert("L")
    draw = ImageDraw.Draw(img)
    k = dpi / 25.4
    font = _font(find_font(), int(4.0 * k / 0.55))
    cells = layout["pages"][0]["cells"]
    for cell in cells[:6]:
        draw.text(((cell["box"][0] + 3) * k, cell["baseline"] * k), cell["char"], fill=15, font=font, anchor="ls")
    line = layout["pages"][0]["lines"][0]
    draw.text(((line["box"][0] + 3) * k, line["baseline"] * k), line["text"], fill=15, font=font, anchor="ls")
    scan = img.rotate(-1.2, resample=Image.Resampling.BICUBIC, fillcolor=235, expand=True)
    scan_path = tmp_path / "scan_sheet.png"
    scan.save(scan_path)
    result = read_sheet(np.asarray(scan), lambda sid: load_layout(ctx.db, sid))
    assert [g.char for g in result.glyphs] == [c["char"] for c in cells[:6]]
    assert result.empty_cells == len(cells) - 6
    assert abs(result.glyphs[0].x_height - 40) < 1e-6
    # full pipeline: auto-detected as a worksheet
    prep.import_paths(profile.id, [scan_path])
    page = ctx.repo.list_pages(profile.id)[0]
    rep = prep.process_page(page.id)
    assert rep.kind == "template_sheet" and rep.glyphs == 6 and rep.error is None
    assert sum(ctx.repo.glyph_counts(profile.id).values()) + ctx.repo.stats(profile.id)["glyphs_pending"] == 6
    sheet_lines = ctx.repo.list_samples(profile.id)
    assert sheet_lines and sheet_lines[0].transcription == line["text"] and sheet_lines[0].origin == "sheet"


def test_worksheet_renders_readable_math_reference(ctx, profile, tmp_path):
    options = SheetOptions(
        only_chars="", words=[], sentences=[],
        equations=[(r"\frac{x+1}{2}", "ułamek: x plus jeden przez dwa")],
    )
    layout, pdf = create_sheet(ctx.db, options, profile.id, profile.name, tmp_path / "math_sheet.pdf")
    math_line = layout["pages"][0]["lines"][0]
    assert layout["version"] == 2
    assert math_line["reference_latex"] == r"\frac{x+1}{2}"
    assert math_line["label"][3] > 10

    doc = pdfium.PdfDocument(pdf)
    rendered = np.asarray(doc[0].render(scale=180 / 72, grayscale=True).to_pil().convert("L"))
    lx, ly, lw, lh = math_line["label"]
    scale = 180 / 25.4
    crop = rendered[int(ly * scale):int((ly + lh) * scale), int(lx * scale):int((lx + lw * 0.72) * scale)]
    assert int((crop < 100).sum()) > 150


def test_page_code_roundtrip():
    for sid, page in [(0, 0), (1, 3), (4095, 31), (1234, 7)]:
        assert decode_page_code(encode_page_code(sid, page)) == (sid, page)
    bits = encode_page_code(12, 2)
    bits[3] ^= 1
    assert decode_page_code(bits) is None


def test_glyph_extraction_from_printed_line():
    img = Image.new("L", (400, 80), 255)
    font = _font(find_font(), 40)
    ImageDraw.Draw(img).text((10, 55), "ażb", fill=0, font=font, anchor="ls")
    cands, reason = extract_glyphs_from_line(np.asarray(img), "ażb")
    assert reason is None and [c.char for c in cands] == ["a", "ż", "b"]
    _, reason = extract_glyphs_from_line(np.asarray(img), "ażbc")
    assert reason is not None
    single = glyph_from_image(np.asarray(img)[:, :40], "a")
    assert single.alpha.max() > 200


def test_manual_glyph_and_library(ctx, prep, profile):
    img = Image.new("L", (60, 80), 255)
    ImageDraw.Draw(img).text((10, 60), "x", fill=0, font=_font(find_font(), 50), anchor="ls")
    glyph = prep.add_glyph_from_image(profile.id, "x", np.asarray(img))
    assert glyph.status == "approved"
    from handwriting.generation.glyph_library import GlyphLibrary

    lib = GlyphLibrary.from_repository(ctx.repo, profile.id)
    assert lib.has("x") and not lib.has("y")
