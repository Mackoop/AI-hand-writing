"""Repository for imported files, pages, line/word samples and glyphs."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from handwriting.core.charset import SUPPORTED_CHARS
from handwriting.core.database import Database, utcnow
from handwriting.core.errors import SampleNotFoundError
from handwriting.core.paths import Workspace
from handwriting.utils.fs import new_id

log = logging.getLogger(__name__)

SampleStatus = Literal["pending", "approved", "rejected"]
ContentType = Literal["text", "math"]
UNCERTAIN_MARKERS = ("?", "□", "[?]", "�")


@dataclass
class SourceFile:
    id: str
    profile_id: str
    original_name: str
    stored_path: str
    sha256: str
    file_type: str
    num_pages: int
    imported_at: str


@dataclass
class Page:
    id: str
    profile_id: str
    source_file_id: str
    page_index: int
    kind: str
    raw_image_path: str
    processed_path: str | None
    thumbnail_path: str | None
    width: int
    height: int
    text_bbox: tuple[int, int, int, int] | None
    preprocess: dict[str, Any]
    status: str
    error: str | None
    created_at: str


@dataclass
class Sample:
    """A line (or line fragment) cut from a page, with its transcription."""

    id: str
    profile_id: str
    page_id: str | None
    line_index: int
    image_path: str
    thumbnail_path: str | None
    bbox: tuple[int, int, int, int]
    baseline_y: float | None
    x_height: float | None
    transcription: str
    content_type: str
    status: str
    origin: str
    notes: str
    created_at: str
    updated_at: str

    @property
    def approved(self) -> bool:
        return self.status == "approved"

    def export_record(self, image_path: str) -> dict[str, Any]:
        """Record in the documented dataset format (JSONL export)."""
        return {
            "sample_id": self.id,
            "writer_id": self.profile_id,
            "source_page_id": self.page_id,
            "image_path": image_path,
            "transcription": self.transcription,
            "content_type": self.content_type,
            "approved": self.approved,
        }


@dataclass
class WordSample:
    id: str
    profile_id: str
    sample_id: str
    page_id: str | None
    word_index: int
    image_path: str
    transcription: str
    bbox: tuple[int, int, int, int]
    status: str


@dataclass
class Glyph:
    """One handwritten variant of a character in the profile's glyph library."""

    id: str
    profile_id: str
    char: str
    image_path: str
    width: int
    height: int
    baseline: float
    x_height: float
    source: str
    source_ref: str | None
    status: str
    created_at: str = ""


@dataclass
class SampleFilter:
    """Filters used by the annotation editor and exports."""

    status: Literal["all", "pending", "approved", "rejected", "unapproved"] = "all"
    missing_transcription: bool = False
    content_type: ContentType | None = None
    problem_chars: bool = False
    page_id: str | None = None
    extra_problem_chars: set[str] = field(default_factory=set)


@dataclass
class GuidedCapture:
    """Audit record for one prompt shown by the guided-writing studio."""

    id: str
    profile_id: str
    sample_id: str | None
    prompt_key: str
    category: str
    prompt_title: str
    transcription: str
    content_type: str
    action: str
    ink_path: str | None
    canvas_width: int
    canvas_height: int
    stroke_count: int
    point_count: int
    duration_ms: int
    pressure_used: bool
    metadata: dict[str, Any]
    created_at: str


def has_problem_chars(text: str, extra: set[str] | None = None) -> bool:
    """True when a transcription contains unsupported/uncertain characters."""
    if any(marker in text for marker in UNCERTAIN_MARKERS):
        return True
    extra = extra or set()
    return any((c not in SUPPORTED_CHARS and not c.isspace()) or c in extra for c in text)


def _bbox(row: Any) -> tuple[int, int, int, int]:
    return int(row["bbox_x"]), int(row["bbox_y"]), int(row["bbox_w"]), int(row["bbox_h"])


def _page(row: Any) -> Page:
    return Page(
        row["id"], row["profile_id"], row["source_file_id"], row["page_index"], row["kind"],
        row["raw_image_path"], row["processed_path"], row["thumbnail_path"], row["width"], row["height"],
        tuple(json.loads(row["text_bbox_json"])) if row["text_bbox_json"] else None,
        json.loads(row["preprocess_json"] or "{}"), row["status"], row["error"], row["created_at"],
    )


def _sample(row: Any) -> Sample:
    return Sample(
        row["id"], row["profile_id"], row["page_id"], row["line_index"], row["image_path"],
        row["thumbnail_path"], _bbox(row), row["baseline_y"], row["x_height"], row["transcription"],
        row["content_type"], row["status"], row["origin"], row["notes"], row["created_at"], row["updated_at"],
    )


def _word(row: Any) -> WordSample:
    return WordSample(row["id"], row["profile_id"], row["sample_id"], row["page_id"], row["word_index"],
                      row["image_path"], row["transcription"], _bbox(row), row["status"])


def _glyph(row: Any) -> Glyph:
    return Glyph(row["id"], row["profile_id"], row["char"], row["image_path"], row["width"], row["height"],
                 row["baseline"], row["x_height"], row["source"], row["source_ref"], row["status"],
                 row["created_at"])


class DataRepository:
    """Data access for everything produced by import and annotation."""

    def __init__(self, db: Database, workspace: Workspace) -> None:
        self.db = db
        self.ws = workspace

    # ------------------------------------------------------------ source files
    def find_source_by_hash(self, profile_id: str, sha256: str) -> SourceFile | None:
        row = self.db.query_one("SELECT * FROM source_files WHERE profile_id = ? AND sha256 = ?", (profile_id, sha256))
        return SourceFile(**dict(row)) if row else None

    def add_source_file(self, profile_id: str, original_name: str, stored_path: Path, sha256: str,
                        file_type: str, num_pages: int, source_id: str | None = None) -> SourceFile:
        record = SourceFile(source_id or new_id("src"), profile_id, original_name, self.ws.rel(stored_path), sha256,
                            file_type, num_pages, utcnow())
        self.db.insert("source_files", record.__dict__)
        return record

    def list_source_files(self, profile_id: str) -> list[SourceFile]:
        rows = self.db.query("SELECT * FROM source_files WHERE profile_id = ? ORDER BY imported_at, rowid", (profile_id,))
        return [SourceFile(**dict(r)) for r in rows]

    # ------------------------------------------------------------------- pages
    def add_page(self, profile_id: str, source_file_id: str, page_index: int, raw_image_path: Path,
                 width: int, height: int, kind: str = "notes") -> Page:
        now = utcnow()
        page_id = new_id("pg")
        self.db.insert("pages", {
            "id": page_id, "profile_id": profile_id, "source_file_id": source_file_id,
            "page_index": page_index, "kind": kind, "raw_image_path": self.ws.rel(raw_image_path),
            "width": width, "height": height, "status": "imported", "created_at": now, "updated_at": now,
        })
        return self.get_page(page_id)

    def update_page(self, page_id: str, **values: Any) -> None:
        if "text_bbox" in values:
            bbox = values.pop("text_bbox")
            values["text_bbox_json"] = json.dumps(list(bbox)) if bbox else None
        if "preprocess" in values:
            values["preprocess_json"] = json.dumps(values.pop("preprocess"), ensure_ascii=False)
        for key in ("processed_path", "thumbnail_path"):
            if isinstance(values.get(key), Path):
                values[key] = self.ws.rel(values[key])
        values["updated_at"] = utcnow()
        self.db.update("pages", page_id, values)

    def get_page(self, page_id: str) -> Page:
        row = self.db.query_one("SELECT * FROM pages WHERE id = ?", (page_id,))
        if row is None:
            raise SampleNotFoundError(f"Strona {page_id} nie istnieje.")
        return _page(row)

    def list_pages(self, profile_id: str, kind: str | None = None) -> list[Page]:
        sql = "SELECT * FROM pages WHERE profile_id = ?"
        params: list[Any] = [profile_id]
        if kind:
            sql += " AND kind = ?"
            params.append(kind)
        sql += " ORDER BY created_at, rowid"
        return [_page(r) for r in self.db.query(sql, tuple(params))]

    def delete_page_samples(self, page_id: str) -> int:
        """Remove all samples of a page (used before re-segmentation)."""
        samples = self.db.query("SELECT id FROM samples WHERE page_id = ?", (page_id,))
        for row in samples:
            self.delete_sample(row["id"])
        return len(samples)

    # ----------------------------------------------------------------- samples
    def add_sample(self, profile_id: str, page_id: str | None, line_index: int, image_path: Path,
                   bbox: tuple[int, int, int, int], thumbnail_path: Path | None = None,
                   baseline_y: float | None = None, x_height: float | None = None,
                   transcription: str = "", content_type: str = "text", status: str = "pending",
                   origin: str = "segmentation", notes: str = "") -> Sample:
        now = utcnow()
        sample_id = new_id("s")
        self.db.insert("samples", {
            "id": sample_id, "profile_id": profile_id, "page_id": page_id, "line_index": line_index,
            "image_path": self.ws.rel(image_path),
            "thumbnail_path": self.ws.rel(thumbnail_path) if thumbnail_path else None,
            "bbox_x": int(bbox[0]), "bbox_y": int(bbox[1]), "bbox_w": int(bbox[2]), "bbox_h": int(bbox[3]),
            "baseline_y": baseline_y, "x_height": x_height, "transcription": transcription,
            "content_type": content_type, "status": status, "origin": origin,
            "notes": notes,
            "created_at": now, "updated_at": now,
        })
        return self.get_sample(sample_id)

    def get_sample(self, sample_id: str) -> Sample:
        row = self.db.query_one("SELECT * FROM samples WHERE id = ?", (sample_id,))
        if row is None:
            raise SampleNotFoundError(f"Próbka {sample_id} nie istnieje.")
        return _sample(row)

    def update_sample(self, sample_id: str, **values: Any) -> Sample:
        """Update selected sample fields (transcription, status, content_type...)."""
        if "bbox" in values:
            x, y, w, h = values.pop("bbox")
            values.update(bbox_x=int(x), bbox_y=int(y), bbox_w=int(w), bbox_h=int(h))
        for key in ("image_path", "thumbnail_path"):
            if isinstance(values.get(key), Path):
                values[key] = self.ws.rel(values[key])
        if "status" in values and values["status"] not in ("pending", "approved", "rejected"):
            raise ValueError(f"Nieznany status: {values['status']}")
        if "content_type" in values and values["content_type"] not in ("text", "math"):
            raise ValueError(f"Nieznany typ treści: {values['content_type']}")
        values["updated_at"] = utcnow()
        if self.db.update("samples", sample_id, values) == 0:
            raise SampleNotFoundError(f"Próbka {sample_id} nie istnieje.")
        return self.get_sample(sample_id)

    def list_samples(self, profile_id: str, flt: SampleFilter | None = None) -> list[Sample]:
        """List samples of a profile in reading order (page, line)."""
        flt = flt or SampleFilter()
        sql = ("SELECT s.* FROM samples s LEFT JOIN pages p ON p.id = s.page_id "
               "WHERE s.profile_id = ?")
        params: list[Any] = [profile_id]
        if flt.status == "unapproved":
            sql += " AND s.status <> 'approved'"
        elif flt.status != "all":
            sql += " AND s.status = ?"
            params.append(flt.status)
        if flt.missing_transcription:
            sql += " AND TRIM(s.transcription) = ''"
        if flt.content_type:
            sql += " AND s.content_type = ?"
            params.append(flt.content_type)
        if flt.page_id:
            sql += " AND s.page_id = ?"
            params.append(flt.page_id)
        sql += " ORDER BY COALESCE(p.created_at, s.created_at), COALESCE(p.rowid, 0), s.line_index, s.bbox_x, s.rowid"
        samples = [_sample(r) for r in self.db.query(sql, tuple(params))]
        if flt.problem_chars:
            samples = [s for s in samples if has_problem_chars(s.transcription, flt.extra_problem_chars)]
        return samples

    def count_samples(self, profile_id: str) -> dict[str, int]:
        rows = self.db.query("SELECT status, COUNT(*) AS n FROM samples WHERE profile_id = ? GROUP BY status",
                             (profile_id,))
        counts = {"pending": 0, "approved": 0, "rejected": 0}
        counts.update({r["status"]: r["n"] for r in rows})
        counts["total"] = sum(counts.values())
        row = self.db.query_one("SELECT COUNT(*) AS n FROM samples WHERE profile_id = ? AND TRIM(transcription) = ''",
                                (profile_id,))
        counts["missing_transcription"] = row["n"] if row else 0
        return counts

    def delete_sample(self, sample_id: str) -> None:
        """Delete a sample, its derived crops and word crops (never the source scan)."""
        sample = self.get_sample(sample_id)
        for word in self.list_words_for_sample(sample_id):
            self.ws.abs(word.image_path).unlink(missing_ok=True)
        for stored in (sample.image_path, sample.thumbnail_path):
            if stored:
                self.ws.abs(stored).unlink(missing_ok=True)
        self.db.execute("DELETE FROM samples WHERE id = ?", (sample_id,))

    # ------------------------------------------------------------------- words
    def replace_words(self, sample: Sample, words: list[dict[str, Any]]) -> list[WordSample]:
        """Replace the word crops of a sample.

        Args:
            words: dicts with ``image_path`` (Path), ``transcription``, ``bbox``,
                ``status`` (``auto``/``uncertain``/``approved``).
        """
        for old in self.list_words_for_sample(sample.id):
            path = self.ws.abs(old.image_path)
            if not any(Path(w["image_path"]).resolve() == path.resolve() for w in words):
                path.unlink(missing_ok=True)
        now = utcnow()
        with self.db.connect() as conn:
            conn.execute("DELETE FROM word_samples WHERE sample_id = ?", (sample.id,))
            for index, word in enumerate(words):
                x, y, w, h = word["bbox"]
                conn.execute(
                    "INSERT INTO word_samples (id, profile_id, sample_id, page_id, word_index, image_path, "
                    "transcription, bbox_x, bbox_y, bbox_w, bbox_h, status, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (new_id("w"), sample.profile_id, sample.id, sample.page_id, index,
                     self.ws.rel(word["image_path"]), word.get("transcription", ""), int(x), int(y), int(w), int(h),
                     word.get("status", "auto"), now),
                )
        return self.list_words_for_sample(sample.id)

    def list_words_for_sample(self, sample_id: str) -> list[WordSample]:
        rows = self.db.query("SELECT * FROM word_samples WHERE sample_id = ? ORDER BY word_index", (sample_id,))
        return [_word(r) for r in rows]

    def list_words(self, profile_id: str, statuses: tuple[str, ...] = ("auto", "approved"),
                   approved_lines_only: bool = True, content_type: str | None = "text") -> list[WordSample]:
        """Word crops usable for training / style references."""
        marks = ", ".join("?" for _ in statuses)
        sql = (f"SELECT w.* FROM word_samples w JOIN samples s ON s.id = w.sample_id "
               f"WHERE w.profile_id = ? AND w.status IN ({marks})")
        params: list[Any] = [profile_id, *statuses]
        if approved_lines_only:
            sql += " AND s.status = 'approved'"
        if content_type:
            sql += " AND s.content_type = ?"
            params.append(content_type)
        sql += " ORDER BY s.page_id, s.line_index, w.word_index"
        return [_word(r) for r in self.db.query(sql, tuple(params))]

    def update_word(self, word_id: str, **values: Any) -> None:
        self.db.update("word_samples", word_id, values)

    # ------------------------------------------------------------------ glyphs
    def add_glyph(self, profile_id: str, char: str, image_path: Path, width: int, height: int,
                  baseline: float, x_height: float, source: str = "manual", source_ref: str | None = None,
                  status: str = "approved") -> Glyph:
        glyph_id = new_id("g")
        self.db.insert("glyphs", {
            "id": glyph_id, "profile_id": profile_id, "char": char, "image_path": self.ws.rel(image_path),
            "width": int(width), "height": int(height), "baseline": float(baseline), "x_height": float(x_height),
            "source": source, "source_ref": source_ref, "status": status, "created_at": utcnow(),
        })
        return self.get_glyph(glyph_id)

    def get_glyph(self, glyph_id: str) -> Glyph:
        row = self.db.query_one("SELECT * FROM glyphs WHERE id = ?", (glyph_id,))
        if row is None:
            raise SampleNotFoundError(f"Glif {glyph_id} nie istnieje.")
        return _glyph(row)

    def list_glyphs(self, profile_id: str, status: str | None = "approved", char: str | None = None) -> list[Glyph]:
        sql = "SELECT * FROM glyphs WHERE profile_id = ?"
        params: list[Any] = [profile_id]
        if status:
            sql += " AND status = ?"
            params.append(status)
        if char is not None:
            sql += " AND char = ?"
            params.append(char)
        sql += " ORDER BY char, created_at, rowid"
        return [_glyph(r) for r in self.db.query(sql, tuple(params))]

    def glyph_counts(self, profile_id: str, status: str = "approved") -> dict[str, int]:
        rows = self.db.query("SELECT char, COUNT(*) AS n FROM glyphs WHERE profile_id = ? AND status = ? GROUP BY char",
                             (profile_id, status))
        return {r["char"]: r["n"] for r in rows}

    def update_glyph(self, glyph_id: str, **values: Any) -> None:
        self.db.update("glyphs", glyph_id, values)

    def delete_glyph(self, glyph_id: str) -> None:
        glyph = self.get_glyph(glyph_id)
        self.ws.abs(glyph.image_path).unlink(missing_ok=True)
        self.db.execute("DELETE FROM glyphs WHERE id = ?", (glyph_id,))

    # --------------------------------------------------------- guided capture
    def add_guided_capture(self, *, profile_id: str, prompt_key: str, category: str,
                           prompt_title: str, transcription: str, content_type: str,
                           action: str, sample_id: str | None = None, ink_path: Path | None = None,
                           canvas_width: int = 0, canvas_height: int = 0,
                           stroke_count: int = 0, point_count: int = 0,
                           duration_ms: int = 0, pressure_used: bool = False,
                           metadata: dict[str, Any] | None = None) -> GuidedCapture:
        if action not in ("saved", "skipped"):
            raise ValueError(f"Nieznana akcja zapisu: {action}")
        capture_id = new_id("cap")
        self.db.insert("guided_captures", {
            "id": capture_id, "profile_id": profile_id, "sample_id": sample_id,
            "prompt_key": prompt_key, "category": category, "prompt_title": prompt_title,
            "transcription": transcription, "content_type": content_type, "action": action,
            "ink_path": self.ws.rel(ink_path) if ink_path else None,
            "canvas_width": int(canvas_width), "canvas_height": int(canvas_height),
            "stroke_count": int(stroke_count), "point_count": int(point_count),
            "duration_ms": int(duration_ms), "pressure_used": int(bool(pressure_used)),
            "metadata_json": json.dumps(metadata or {}, ensure_ascii=False), "created_at": utcnow(),
        })
        return self.get_guided_capture(capture_id)

    def get_guided_capture(self, capture_id: str) -> GuidedCapture:
        row = self.db.query_one("SELECT * FROM guided_captures WHERE id = ?", (capture_id,))
        if row is None:
            raise SampleNotFoundError(f"Zapis sesji {capture_id} nie istnieje.")
        data = dict(row)
        data["pressure_used"] = bool(data.pop("pressure_used"))
        data["metadata"] = json.loads(data.pop("metadata_json") or "{}")
        return GuidedCapture(**data)

    def guided_capture_counts(self, profile_id: str) -> dict[str, Any]:
        """Counts used by the adaptive prompt scheduler and progress panel."""
        rows = self.db.query(
            "SELECT category, action, COUNT(*) AS n FROM guided_captures "
            "WHERE profile_id = ? GROUP BY category, action", (profile_id,)
        )
        categories: dict[str, dict[str, int]] = {}
        totals = {"saved": 0, "skipped": 0}
        for row in rows:
            category = categories.setdefault(row["category"], {"saved": 0, "skipped": 0})
            category[row["action"]] = int(row["n"])
            totals[row["action"]] += int(row["n"])
        prompt_rows = self.db.query(
            "SELECT prompt_key, action, COUNT(*) AS n FROM guided_captures "
            "WHERE profile_id = ? GROUP BY prompt_key, action", (profile_id,)
        )
        prompts: dict[str, dict[str, int]] = {}
        for row in prompt_rows:
            prompts.setdefault(row["prompt_key"], {"saved": 0, "skipped": 0})[row["action"]] = int(row["n"])
        return {**totals, "categories": categories, "prompts": prompts}

    # ------------------------------------------------------------------- stats
    def stats(self, profile_id: str) -> dict[str, int]:
        """Counts shown on the dashboard."""
        counts = self.count_samples(profile_id)

        def scalar(sql: str) -> int:
            row = self.db.query_one(sql, (profile_id,))
            return int(row[0]) if row else 0

        return {
            "source_files": scalar("SELECT COUNT(*) FROM source_files WHERE profile_id = ?"),
            "pages": scalar("SELECT COUNT(*) FROM pages WHERE profile_id = ?"),
            "samples": counts["total"],
            "approved": counts["approved"],
            "pending": counts["pending"],
            "rejected": counts["rejected"],
            "missing_transcription": counts["missing_transcription"],
            "words": scalar("SELECT COUNT(*) FROM word_samples WHERE profile_id = ? AND status IN ('auto', 'approved')"),
            "glyphs": scalar("SELECT COUNT(*) FROM glyphs WHERE profile_id = ? AND status = 'approved'"),
            "glyphs_pending": scalar("SELECT COUNT(*) FROM glyphs WHERE profile_id = ? AND status = 'pending'"),
        }
