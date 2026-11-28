"""SQLite storage: connection handling and schema.

The database is shared by the Streamlit process and the CLI, so it runs in
WAL mode with a busy timeout. Every table that holds
user data has a ``profile_id`` column; repositories always filter by it so
profiles never mix their data.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS profiles (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    description   TEXT NOT NULL DEFAULT '',
    settings_json TEXT NOT NULL DEFAULT '{}',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_files (
    id            TEXT PRIMARY KEY,
    profile_id    TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    original_name TEXT NOT NULL,
    stored_path   TEXT NOT NULL,
    sha256        TEXT NOT NULL,
    file_type     TEXT NOT NULL,
    num_pages     INTEGER NOT NULL DEFAULT 0,
    imported_at   TEXT NOT NULL,
    UNIQUE (profile_id, sha256)
);

CREATE TABLE IF NOT EXISTS pages (
    id              TEXT PRIMARY KEY,
    profile_id      TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    source_file_id  TEXT NOT NULL REFERENCES source_files(id) ON DELETE CASCADE,
    page_index      INTEGER NOT NULL,
    kind            TEXT NOT NULL DEFAULT 'notes',
    raw_image_path  TEXT NOT NULL,
    processed_path  TEXT,
    thumbnail_path  TEXT,
    width           INTEGER NOT NULL DEFAULT 0,
    height          INTEGER NOT NULL DEFAULT 0,
    text_bbox_json  TEXT,
    preprocess_json TEXT NOT NULL DEFAULT '{}',
    status          TEXT NOT NULL DEFAULT 'imported',
    error           TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pages_profile ON pages(profile_id);

CREATE TABLE IF NOT EXISTS samples (
    id             TEXT PRIMARY KEY,
    profile_id     TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    page_id        TEXT REFERENCES pages(id) ON DELETE CASCADE,
    line_index     INTEGER NOT NULL DEFAULT 0,
    image_path     TEXT NOT NULL,
    thumbnail_path TEXT,
    bbox_x         INTEGER NOT NULL DEFAULT 0,
    bbox_y         INTEGER NOT NULL DEFAULT 0,
    bbox_w         INTEGER NOT NULL DEFAULT 0,
    bbox_h         INTEGER NOT NULL DEFAULT 0,
    baseline_y     REAL,
    x_height       REAL,
    transcription  TEXT NOT NULL DEFAULT '',
    content_type   TEXT NOT NULL DEFAULT 'text' CHECK (content_type IN ('text', 'math')),
    status         TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    origin         TEXT NOT NULL DEFAULT 'segmentation',
    notes          TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_samples_profile ON samples(profile_id, status);
CREATE INDEX IF NOT EXISTS idx_samples_page ON samples(page_id, line_index);

CREATE TABLE IF NOT EXISTS word_samples (
    id            TEXT PRIMARY KEY,
    profile_id    TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    sample_id     TEXT NOT NULL REFERENCES samples(id) ON DELETE CASCADE,
    page_id       TEXT,
    word_index    INTEGER NOT NULL,
    image_path    TEXT NOT NULL,
    transcription TEXT NOT NULL DEFAULT '',
    bbox_x        INTEGER NOT NULL DEFAULT 0,
    bbox_y        INTEGER NOT NULL DEFAULT 0,
    bbox_w        INTEGER NOT NULL DEFAULT 0,
    bbox_h        INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'auto' CHECK (status IN ('auto', 'uncertain', 'approved', 'rejected')),
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_words_profile ON word_samples(profile_id, status);
CREATE INDEX IF NOT EXISTS idx_words_sample ON word_samples(sample_id, word_index);

CREATE TABLE IF NOT EXISTS glyphs (
    id          TEXT PRIMARY KEY,
    profile_id  TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    char        TEXT NOT NULL,
    image_path  TEXT NOT NULL,
    width       INTEGER NOT NULL,
    height      INTEGER NOT NULL,
    baseline    REAL NOT NULL,
    x_height    REAL NOT NULL,
    source      TEXT NOT NULL DEFAULT 'manual',
    source_ref  TEXT,
    status      TEXT NOT NULL DEFAULT 'approved' CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_glyphs_profile ON glyphs(profile_id, char, status);

CREATE TABLE IF NOT EXISTS sheet_layouts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id  TEXT,
    layout_json TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ratings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id  TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    model_ref   TEXT NOT NULL,
    item_ref    TEXT NOT NULL,
    score       INTEGER NOT NULL CHECK (score BETWEEN 1 AND 5),
    comment     TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ratings_profile ON ratings(profile_id, model_ref);

CREATE TABLE IF NOT EXISTS guided_captures (
    id              TEXT PRIMARY KEY,
    profile_id      TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    sample_id       TEXT REFERENCES samples(id) ON DELETE SET NULL,
    prompt_key      TEXT NOT NULL,
    category        TEXT NOT NULL,
    prompt_title    TEXT NOT NULL,
    transcription   TEXT NOT NULL,
    content_type    TEXT NOT NULL CHECK (content_type IN ('text', 'math')),
    action          TEXT NOT NULL CHECK (action IN ('saved', 'skipped')),
    ink_path        TEXT,
    canvas_width    INTEGER NOT NULL DEFAULT 0,
    canvas_height   INTEGER NOT NULL DEFAULT 0,
    stroke_count    INTEGER NOT NULL DEFAULT 0,
    point_count     INTEGER NOT NULL DEFAULT 0,
    duration_ms     INTEGER NOT NULL DEFAULT 0,
    pressure_used   INTEGER NOT NULL DEFAULT 0,
    metadata_json   TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_guided_captures_profile
    ON guided_captures(profile_id, action, category);
CREATE INDEX IF NOT EXISTS idx_guided_captures_prompt
    ON guided_captures(profile_id, prompt_key, action);
"""


def utcnow() -> str:
    """Current UTC time as ISO-8601 string (seconds precision)."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    """Thin wrapper around :mod:`sqlite3` with schema initialization.

    Connections are opened per operation (cheap for SQLite) which keeps the
    object safe to share between Streamlit threads.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._init_lock = threading.Lock()
        self._initialized = False

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        return conn

    def initialize(self) -> None:
        """Create tables if needed (idempotent)."""
        with self._init_lock:
            if self._initialized:
                return
            conn = self._connect()
            try:
                conn.execute("PRAGMA journal_mode = WAL")
                conn.executescript(SCHEMA)
                row = conn.execute("SELECT version FROM schema_version").fetchone()
                if row is None:
                    conn.execute("INSERT INTO schema_version(version) VALUES (?)", (SCHEMA_VERSION,))
                elif row["version"] > SCHEMA_VERSION:
                    log.warning("Baza ma nowszą wersję schematu (%s) niż aplikacja (%s)", row["version"], SCHEMA_VERSION)
                elif row["version"] < SCHEMA_VERSION:
                    # Migrations are additive: SCHEMA has already created any new
                    # tables and indexes before the version is advanced.
                    conn.execute("UPDATE schema_version SET version = ?", (SCHEMA_VERSION,))
            finally:
                conn.close()
            self._initialized = True

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection inside a transaction (commit on success)."""
        self.initialize()
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        """Run a SELECT and return all rows."""
        with self.connect() as conn:
            return conn.execute(sql, params).fetchall()

    def query_one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute(sql, params).fetchone()

    def execute(self, sql: str, params: tuple | dict = ()) -> int:
        """Run a modifying statement; returns affected row count."""
        with self.connect() as conn:
            return conn.execute(sql, params).rowcount

    def insert(self, table: str, values: dict[str, Any]) -> None:
        """Insert a row from a dict (column names are trusted identifiers)."""
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        with self.connect() as conn:
            conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values()))

    def update(self, table: str, row_id: Any, values: dict[str, Any], id_column: str = "id") -> int:
        """Update columns of a row identified by ``id_column``."""
        if not values:
            return 0
        sets = ", ".join(f"{k} = ?" for k in values)
        with self.connect() as conn:
            return conn.execute(
                f"UPDATE {table} SET {sets} WHERE {id_column} = ?", (*values.values(), row_id)
            ).rowcount
