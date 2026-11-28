"""Filesystem helpers: ids, slugs, hashing and atomic writes."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import unicodedata
import uuid
from pathlib import Path

_POLISH_TRANSLIT = str.maketrans(
    {
        "ą": "a", "ć": "c", "ę": "e", "ł": "l", "ń": "n", "ó": "o", "ś": "s", "ź": "z", "ż": "z",
        "Ą": "A", "Ć": "C", "Ę": "E", "Ł": "L", "Ń": "N", "Ó": "O", "Ś": "S", "Ź": "Z", "Ż": "Z",
    }
)


def slugify(text: str, max_length: int = 48) -> str:
    """Convert free text (e.g. profile name) to a filesystem-safe identifier.

    >>> slugify("Moje pismo – staranne!")
    'moje_pismo_staranne'
    """
    text = text.translate(_POLISH_TRANSLIT)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    return text[:max_length].strip("_") or "profil"


def new_id(prefix: str = "") -> str:
    """Return a short random identifier, optionally prefixed (``pg_1a2b3c4d5e6f``)."""
    token = uuid.uuid4().hex[:12]
    return f"{prefix}_{token}" if prefix else token


def sha256_file(path: str | Path, chunk_size: int = 1 << 20) -> str:
    """Compute the SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_bytes(path: str | Path, data: bytes) -> None:
    """Write bytes to ``path`` atomically (temp file + rename)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def atomic_write_text(path: str | Path, text: str, encoding: str = "utf-8") -> None:
    """Write text to ``path`` atomically."""
    atomic_write_bytes(path, text.encode(encoding))


def ensure_dir(path: str | Path) -> Path:
    """Create directory (and parents) if needed and return it as :class:`Path`."""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def is_writable_dir(path: str | Path) -> bool:
    """Check whether a directory exists (or can be created) and is writable."""
    try:
        directory = ensure_dir(path)
        probe = directory / f".write_test_{uuid.uuid4().hex[:6]}"
        probe.write_bytes(b"ok")
        probe.unlink()
        return True
    except OSError:
        return False


def human_size(num_bytes: float) -> str:
    """Format a byte count, e.g. ``1.5 GB``."""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num_bytes) < 1024 or unit == "TB":
            return f"{num_bytes:.1f} {unit}" if unit != "B" else f"{int(num_bytes)} B"
        num_bytes /= 1024
    return f"{num_bytes:.1f} TB"
