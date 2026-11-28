"""Data preparation service: import → preprocessing → segmentation → samples.

Used by the CLI (``prepare``) and by the Streamlit screens (import, annotation
editor, glyph library). All operations are scoped to one profile.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from handwriting.core.config import DataConfig, ImportSettings, PreprocessSettings, SegmentationSettings
from handwriting.core.context import AppContext
from handwriting.core.errors import DataImportError, HandwritingError, SampleNotFoundError, SegmentationError
from handwriting.core.ink import estimate_metrics
from handwriting.data.glyph_extraction import GlyphCandidate, extract_glyphs_from_line, glyph_from_image
from handwriting.data.importer import Importer, ImportResult
from handwriting.data.preprocessing import preprocess_page
from handwriting.data.repository import Glyph, Page, Sample, SampleFilter
from handwriting.data.segmentation import (
    WordSegment,
    gaps_between_words,
    segment_lines,
    segment_words,
    segment_words_at,
    word_gaps,
)
from handwriting.data.sheet_reader import SheetReadResult, detect_sheet, read_sheet
from handwriting.data.template_sheet import load_layout
from handwriting.data.transcription import LineTranscription
from handwriting.utils.fs import atomic_write_text, new_id
from handwriting.utils.images import load_gray, save_png, save_thumbnail
from handwriting.utils.text import collapse_whitespace, normalize_text, split_words

log = logging.getLogger(__name__)

ProgressFn = Callable[[float, str], None]


@dataclass
class PageReport:
    page_id: str
    kind: str
    lines: int = 0
    glyphs: int = 0
    empty_cells: int = 0
    steps: dict = field(default_factory=dict)
    error: str | None = None


@dataclass
class PrepareReport:
    imported: list[ImportResult] = field(default_factory=list)
    pages: list[PageReport] = field(default_factory=list)

    def summary(self) -> str:
        new_files = sum(1 for r in self.imported if not r.skipped)
        skipped = sum(1 for r in self.imported if r.skipped)
        lines = sum(p.lines for p in self.pages)
        glyphs = sum(p.glyphs for p in self.pages)
        errors = sum(1 for p in self.pages if p.error)
        return (f"Pliki: {new_files} nowych, {skipped} pominiętych; strony: {len(self.pages)} "
                f"(błędy: {errors}); linie: {lines}; glify z arkuszy: {glyphs}")


class DataPreparation:
    """High-level data operations for one application context."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.repo = ctx.repo
        self.ws = ctx.workspace

    # ------------------------------------------------------------------ import
    def import_paths(self, profile_id: str, inputs: list[str | Path], settings: ImportSettings | None = None) -> list[ImportResult]:
        self.ctx.profiles.get(profile_id)
        return Importer(self.repo, settings).import_paths(profile_id, inputs)

    def import_upload(self, profile_id: str, filename: str, data: bytes,
                      settings: ImportSettings | None = None) -> ImportResult:
        self.ctx.profiles.get(profile_id)
        return Importer(self.repo, settings).import_bytes(profile_id, filename, data)

    def prepare(self, config: DataConfig, progress: ProgressFn | None = None) -> PrepareReport:
        """``cli prepare``: import inputs and process every not-yet-processed page."""
        profile = self.ctx.profiles.find(config.profile)
        report = PrepareReport()
        if config.inputs:
            report.imported = self.import_paths(profile.id, config.inputs, config.importing)
        pending = [p for p in self.repo.list_pages(profile.id) if p.status in ("imported", "failed")]
        for i, page in enumerate(pending):
            if progress:
                progress(i / max(1, len(pending)), f"Strona {i + 1}/{len(pending)}")
            report.pages.append(self.process_page(page.id, config.preprocessing, config.segmentation, config.kind))
        if progress:
            progress(1.0, "Gotowe")
        return report

    # --------------------------------------------------------------- pages
    def process_page(self, page_id: str, preprocess: PreprocessSettings | None = None,
                     segmentation: SegmentationSettings | None = None, kind: str = "auto",
                     replace_existing: bool = False) -> PageReport:
        """Preprocess and segment one page (or read it as a worksheet).

        Existing samples of the page are kept unless ``replace_existing``;
        re-segmenting a page with transcriptions requires that flag.
        """
        page = self.repo.get_page(page_id)
        existing = self.repo.list_samples(page.profile_id, SampleFilter(page_id=page_id))
        if existing and not replace_existing:
            raise SegmentationError(
                f"Strona ma już {len(existing)} próbek.",
                hint="Ponowne przetworzenie usunie je (także transkrypcje) — potwierdź opcją replace_existing.")
        if existing:
            self.repo.delete_page_samples(page_id)
        report = PageReport(page_id, page.kind)
        try:
            raw = load_gray(self.ws.abs(page.raw_image_path))
            is_sheet = kind in ("auto", "template_sheet") and detect_sheet(raw) is not None
            if not is_sheet and kind == "template_sheet":
                raise DataImportError("Strona nie wygląda na arkusz pisma (brak znaczników).")
            if is_sheet:
                self._process_sheet(page, raw, report)
            else:
                self._process_notes(page, raw, preprocess or PreprocessSettings(), segmentation or SegmentationSettings(), report)
        except HandwritingError as exc:
            report.error = exc.describe()
            self.repo.update_page(page_id, status="failed", error=exc.message)
            log.warning("Strona %s: %s", page_id, exc.message)
        except Exception as exc:  # keep batch processing alive, but record the failure
            log.exception("Nieoczekiwany błąd przetwarzania strony %s", page_id)
            report.error = str(exc)
            self.repo.update_page(page_id, status="failed", error=str(exc))
        return report

    def _page_files(self, page: Page) -> tuple[Path, Path]:
        paths = self.ws.profile_paths(page.profile_id).ensure()
        return paths.pages / f"{page.id}_proc.png", paths.thumbnails / f"{page.id}.jpg"

    def _process_notes(self, page: Page, raw: np.ndarray, pre: PreprocessSettings, seg: SegmentationSettings,
                       report: PageReport) -> None:
        result = preprocess_page(raw, pre)
        processed_path, thumb_path = self._page_files(page)
        save_png(result.image, processed_path)
        save_thumbnail(result.image, thumb_path, 480)
        lines = segment_lines(result.image, result.text_bbox, seg)
        for index, line in enumerate(lines):
            self._add_line_sample(page, index, line.image, line.bbox, line.baseline, line.x_height, "", "text",
                                  origin="segmentation")
        report.kind = "notes"
        report.lines = len(lines)
        report.steps = result.steps
        self.repo.update_page(page.id, kind="notes", processed_path=processed_path, thumbnail_path=thumb_path,
                              text_bbox=result.text_bbox, preprocess=result.steps, status="segmented", error=None,
                              width=int(result.image.shape[1]), height=int(result.image.shape[0]))

    def _process_sheet(self, page: Page, raw: np.ndarray, report: PageReport) -> None:
        result: SheetReadResult = read_sheet(raw, lambda sid: load_layout(self.ctx.db, sid))
        processed_path, thumb_path = self._page_files(page)
        save_png(result.warped, processed_path)
        save_thumbnail(result.warped, thumb_path, 480)
        glyph_dir = self.ws.profile_paths(page.profile_id).glyphs
        for glyph in result.glyphs:
            path = glyph_dir / f"{new_id('g')}.png"
            save_png(glyph.alpha, path)
            self.repo.add_glyph(page.profile_id, glyph.char, path, glyph.alpha.shape[1], glyph.alpha.shape[0],
                                glyph.baseline, glyph.x_height, source="sheet",
                                source_ref=f"{page.id}:{result.sheet_id}", status="pending" if glyph.suspicious else "approved")
        for index, line in enumerate(result.lines):
            self._add_line_sample(page, index, line.image, line.bbox, line.baseline, line.x_height, line.text,
                                  line.kind, origin="sheet")
        report.kind = "template_sheet"
        report.glyphs = len(result.glyphs)
        report.empty_cells = result.empty_cells
        report.lines = len(result.lines)
        report.steps = {"sheet_id": result.sheet_id, "sheet_page": result.page_index + 1}
        self.repo.update_page(page.id, kind="template_sheet", processed_path=processed_path, thumbnail_path=thumb_path,
                              preprocess=report.steps, status="segmented", error=None,
                              width=int(result.warped.shape[1]), height=int(result.warped.shape[0]))

    # -------------------------------------------------------------- samples
    def _add_line_sample(self, page: Page | None, index: int, image: np.ndarray, bbox: tuple[int, int, int, int],
                         baseline: float, x_height: float, transcription: str, content_type: str,
                         origin: str, profile_id: str | None = None) -> Sample:
        profile_id = profile_id or (page.profile_id if page else None)
        assert profile_id is not None
        paths = self.ws.profile_paths(profile_id).ensure()
        sample_key = new_id("line")
        image_path = paths.lines / f"{sample_key}.png"
        thumb_path = paths.thumbnails / f"{sample_key}.jpg"
        save_png(image, image_path)
        save_thumbnail(image, thumb_path, 360)
        sample = self.repo.add_sample(profile_id, page.id if page else None, index, image_path, bbox, thumb_path,
                                      baseline, x_height, transcription, content_type, "pending", origin)
        if transcription:
            self.update_words(sample)
        return sample

    def sample_image(self, sample: Sample) -> np.ndarray:
        return load_gray(self.ws.abs(sample.image_path))

    def set_transcription(self, sample_id: str, text: str, content_type: str | None = None) -> Sample:
        """Save a transcription (NFC-normalized) and re-split the line into words."""
        values: dict = {"transcription": collapse_whitespace(normalize_text(text, typographic=False))}
        if content_type is not None:
            values["content_type"] = content_type
        sample = self.repo.update_sample(sample_id, **values)
        self.update_words(sample)
        return sample

    def set_status(self, sample_id: str, status: str) -> Sample:
        sample = self.repo.get_sample(sample_id)
        if status == "approved" and not sample.transcription.strip():
            raise SegmentationError("Nie można zatwierdzić próbki bez transkrypcji.")
        return self.repo.update_sample(sample_id, status=status)

    def set_content_type(self, sample_id: str, content_type: str) -> Sample:
        sample = self.repo.update_sample(sample_id, content_type=content_type)
        self.update_words(sample)
        return sample

    def update_words(self, sample: Sample, gap_factor: float = 0.45) -> int:
        """(Re)create word crops of a text line using its transcription."""
        if sample.content_type != "text" or not sample.transcription.strip():
            self.repo.replace_words(sample, [])
            return 0
        image = self.sample_image(sample)
        words = split_words(sample.transcription)
        segments, confident = segment_words(image, len(words), sample.x_height, gap_factor)
        return self._save_words(sample, segments, words, "auto" if confident else "uncertain")

    def _save_words(self, sample: Sample, segments: list[WordSegment], words: list[str], status: str) -> int:
        word_dir = self.ws.profile_paths(sample.profile_id).words
        records = []
        match = len(segments) == len(words)
        for i, seg in enumerate(segments):
            path = word_dir / f"{sample.id}_{i:02d}.png"
            save_png(seg.image, path)
            records.append({"image_path": path, "transcription": words[i] if match else "", "bbox": seg.bbox,
                            "status": status})
        self.repo.replace_words(sample, records)
        return len(records)

    def approve_word_split(self, sample_id: str) -> None:
        """User confirmed the word boxes of a line (used for training)."""
        for word in self.repo.list_words_for_sample(sample_id):
            if word.transcription:
                self.repo.update_word(word.id, status="approved")

    def word_split_matches(self, sample: Sample) -> bool:
        """The line is cut into exactly as many words as its transcription has."""
        return len(self.repo.list_words_for_sample(sample.id)) == len(split_words(sample.transcription))

    def approve_line(self, sample_id: str) -> bool:
        """Approve a line together with its word split (the user has seen both).

        Returns:
            ``True`` when the words go to training, ``False`` when the number of
            word crops does not match the transcription (the line is approved,
            its words are not).
        """
        sample = self.set_status(sample_id, "approved")
        if sample.content_type != "text":
            return True
        if not self.word_split_matches(sample):
            return False
        self.approve_word_split(sample_id)
        return True

    def word_boundaries(self, sample: Sample) -> tuple[list[tuple[int, int]], list[int]]:
        """Candidate cut places of a text line and the indices of those its word crops use."""
        gaps = word_gaps(self.sample_image(sample))
        return gaps, gaps_between_words(gaps, [w.bbox for w in self.repo.list_words_for_sample(sample.id)])

    def set_word_boundaries(self, sample_id: str, gap_indices: list[int]) -> int:
        """Cut a line into words at the chosen gaps (split corrected by the user, marked approved)."""
        sample = self.repo.get_sample(sample_id)
        words = split_words(sample.transcription)
        chosen = sorted(set(gap_indices))
        if len(chosen) + 1 != len(words):
            raise SegmentationError(f"Wybrano {len(chosen)} przerw, a transkrypcja ma {len(words)} słów — "
                                    f"potrzeba dokładnie {max(0, len(words) - 1)} przerw.")
        image = self.sample_image(sample)
        gaps = word_gaps(image)
        if any(not 0 <= i < len(gaps) for i in chosen):
            raise SegmentationError("Wybrana przerwa nie istnieje na obrazie linii (odśwież stronę).")
        segments = segment_words_at(image, [gaps[i] for i in chosen])
        if len(segments) != len(words):
            raise SegmentationError(f"Po cięciu wyszło {len(segments)} słów zamiast {len(words)}.")
        return self._save_words(sample, segments, words, "approved")

    def apply_transcription(self, sample_id: str, result: LineTranscription, source: str) -> Sample:
        """Save an automatic transcription as a proposal (the line stays unapproved)."""
        if not result.legible:
            return self.repo.update_sample(sample_id, notes=f"{source}: nieczytelne albo to nie jest pojedyncza "
                                                            "linia pisma (np. cała strona, rysunek)")
        self.repo.update_sample(sample_id, notes=f"{source}: propozycja do sprawdzenia")
        return self.set_transcription(sample_id, result.text, result.content_type)

    def delete_sample(self, sample_id: str) -> None:
        self.repo.delete_sample(sample_id)

    def split_sample(self, sample_id: str, position: int, orientation: str = "vertical",
                     transcriptions: tuple[str, str] | None = None) -> tuple[Sample, Sample]:
        """Split a fragment in two.

        Args:
            position: pixel offset of the cut inside the sample image.
            orientation: ``vertical`` (cut at x — left/right parts) or
                ``horizontal`` (cut at y — top/bottom parts, e.g. two merged lines).
        """
        sample = self.repo.get_sample(sample_id)
        image = self.sample_image(sample)
        h, w = image.shape
        limit = w if orientation == "vertical" else h
        if not 2 <= position <= limit - 2:
            raise SegmentationError(f"Pozycja podziału {position} jest poza obrazem (0–{limit}).")
        x, y, bw, bh = sample.bbox
        if orientation == "vertical":
            parts = [(image[:, :position], (x, y, position, bh)), (image[:, position:], (x + position, y, bw - position, bh))]
        else:
            parts = [(image[:position], (x, y, bw, position)), (image[position:], (x, y + position, bw, bh - position))]
        texts = transcriptions or (sample.transcription, "")
        page = self.repo.get_page(sample.page_id) if sample.page_id else None
        created = []
        for k, ((crop, bbox), text) in enumerate(zip(parts, texts)):
            baseline, x_height = estimate_metrics(255 - crop, threshold=80)
            created.append(self._add_line_sample(page, sample.line_index, crop, bbox, baseline, x_height, text,
                                                 sample.content_type, "split", profile_id=sample.profile_id))
        self.repo.delete_sample(sample_id)
        return created[0], created[1]

    def merge_samples(self, sample_ids: list[str]) -> Sample:
        """Merge fragments of the same page into one sample (union of boxes)."""
        if len(sample_ids) < 2:
            raise SegmentationError("Do połączenia potrzebne są co najmniej dwie próbki.")
        samples = [self.repo.get_sample(s) for s in sample_ids]
        page_ids = {s.page_id for s in samples}
        if len(page_ids) != 1 or None in page_ids:
            raise SegmentationError("Można łączyć tylko fragmenty z tej samej strony.")
        page = self.repo.get_page(samples[0].page_id)  # type: ignore[arg-type]
        if not page.processed_path:
            raise SegmentationError("Strona nie ma przetworzonego obrazu.")
        page_img = load_gray(self.ws.abs(page.processed_path))
        x0 = min(s.bbox[0] for s in samples)
        y0 = min(s.bbox[1] for s in samples)
        x1 = max(s.bbox[0] + s.bbox[2] for s in samples)
        y1 = max(s.bbox[1] + s.bbox[3] for s in samples)
        crop = page_img[y0:y1, x0:x1].copy()
        horizontal = (max(s.bbox[1] for s in samples) - y0) < 0.5 * min(s.bbox[3] for s in samples)
        ordered = sorted(samples, key=lambda s: (s.bbox[0], s.bbox[1]) if horizontal else (s.bbox[1], s.bbox[0]))
        text = " ".join(s.transcription for s in ordered if s.transcription.strip())
        baseline, x_height = estimate_metrics(255 - crop, threshold=80)
        merged = self._add_line_sample(page, min(s.line_index for s in samples), crop, (x0, y0, x1 - x0, y1 - y0),
                                       baseline, x_height, text, samples[0].content_type, "merge")
        for s in samples:
            self.repo.delete_sample(s.id)
        return merged

    # --------------------------------------------------------------- glyphs
    def extract_glyphs_from_samples(self, profile_id: str, only_approved: bool = True) -> dict[str, int]:
        """Cut glyph candidates (status *pending*) from transcribed text lines."""
        flt = SampleFilter(status="approved" if only_approved else "all", content_type="text")
        stats = {"lines": 0, "extracted_lines": 0, "glyphs": 0, "skipped": 0}
        glyph_dir = self.ws.profile_paths(profile_id).glyphs
        existing_refs = {g.source_ref for g in self.repo.list_glyphs(profile_id, status=None) if g.source == "line"}
        for sample in self.repo.list_samples(profile_id, flt):
            if not sample.transcription.strip():
                continue
            stats["lines"] += 1
            if any(ref and ref.startswith(sample.id) for ref in existing_refs):
                continue
            candidates, reason = extract_glyphs_from_line(self.sample_image(sample), sample.transcription,
                                                          sample.baseline_y, sample.x_height)
            if reason:
                stats["skipped"] += 1
                continue
            stats["extracted_lines"] += 1
            for i, cand in enumerate(candidates):
                self._save_glyph(profile_id, cand, glyph_dir, "line", f"{sample.id}:{i}", "pending")
                stats["glyphs"] += 1
        return stats

    def _save_glyph(self, profile_id: str, cand: GlyphCandidate, glyph_dir: Path, source: str, ref: str | None,
                    status: str) -> Glyph:
        path = glyph_dir / f"{new_id('g')}.png"
        save_png(cand.alpha, path)
        return self.repo.add_glyph(profile_id, cand.char, path, cand.alpha.shape[1], cand.alpha.shape[0],
                                   cand.baseline, cand.x_height, source=source, source_ref=ref, status=status)

    def add_glyph_from_image(self, profile_id: str, char: str, gray: np.ndarray, baseline: float | None = None,
                             x_height: float | None = None) -> Glyph:
        """Add a manually uploaded/cut character image to the library."""
        if len(char) != 1:
            raise SampleNotFoundError("Podaj dokładnie jeden znak.")
        cand = glyph_from_image(gray, char, baseline, x_height)
        return self._save_glyph(profile_id, cand, self.ws.profile_paths(profile_id).ensure().glyphs, "manual", None,
                                "approved")

    # --------------------------------------------------------------- export
    def export_jsonl(self, profile_id: str, path: str | Path, only_approved: bool = False,
                     include_words: bool = False, absolute_paths: bool = False) -> int:
        """Export samples to JSONL (one record per line, documented format).

        Image paths are written relative to the JSONL file (portable) unless
        ``absolute_paths`` is set.
        """
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        flt = SampleFilter(status="approved" if only_approved else "all")

        def img_path(stored: str) -> str:
            absolute = self.ws.abs(stored).resolve()
            if absolute_paths:
                return absolute.as_posix()
            try:
                return Path(os.path.relpath(absolute, path.parent.resolve())).as_posix()
            except ValueError:  # different drive on Windows
                return absolute.as_posix()

        lines = []
        for sample in self.repo.list_samples(profile_id, flt):
            record = sample.export_record(img_path(sample.image_path))
            if include_words:
                record["words"] = [
                    {"word_id": w.id, "image_path": img_path(w.image_path), "transcription": w.transcription,
                     "status": w.status}
                    for w in self.repo.list_words_for_sample(sample.id)
                ]
            lines.append(json.dumps(record, ensure_ascii=False))
        atomic_write_text(path, "\n".join(lines) + ("\n" if lines else ""))
        return len(lines)
