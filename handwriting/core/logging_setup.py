"""Logging configuration.

Two log files are used:

* ``logs/app.log`` — application (UI, CLI, data preparation, generation),
* ``logs/training.log`` — training processes.

Privacy rule: log identifiers, counts and file names — never full user
transcriptions or generated text.
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_FORMAT = "%(asctime)s %(levelname)-7s [%(process)d] %(name)s: %(message)s"
_configured: set[str] = set()


def setup_logging(logs_dir: str | Path, channel: str = "app", level: int = logging.INFO,
                  console: bool = True) -> Path:
    """Configure the root logger to write to ``<logs_dir>/<channel>.log``.

    Safe to call multiple times (Streamlit reruns): handlers are added once
    per channel.

    Returns:
        Path of the log file.
    """
    logs_dir = Path(logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / f"{channel}.log"
    root = logging.getLogger()
    root.setLevel(level)
    key = str(log_path.resolve())
    if key not in _configured:
        file_handler = RotatingFileHandler(log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(file_handler)
        _configured.add(key)
    if console and "console" not in _configured:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        stream.setLevel(logging.WARNING)
        root.addHandler(stream)
        _configured.add("console")
    for noisy in ("PIL", "matplotlib", "urllib3", "httpx", "fsspec", "watchdog", "h5py", "numba"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return log_path


def add_file_handler(path: str | Path, logger_name: str | None = None) -> logging.Handler:
    """Attach an extra file handler (e.g. per-run training log). Returns it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter(_FORMAT))
    logging.getLogger(logger_name).addHandler(handler)
    return handler
