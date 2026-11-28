"""Environment diagnostics (``python -m handwriting.cli diagnose`` / ``scripts/diagnose.py``).

Checks everything that commonly breaks a local installation: Python and
package versions, writable directories, the SQLite database, fonts and the
optional Tesseract OCR. Nothing is sent
anywhere; the report contains no user content.
"""

from __future__ import annotations

import importlib.metadata as metadata
import platform
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from handwriting.core.config import AppConfig
from handwriting.core.paths import Workspace, project_root
from handwriting.utils.fs import human_size, is_writable_dir

OK, WARN, ERROR, INFO = "ok", "warn", "error", "info"
SYMBOLS = {OK: "[OK]  ", WARN: "[UWAGA]", ERROR: "[BŁĄD]", INFO: "[INFO]"}

REQUIRED_PACKAGES = (
    ("numpy", "numpy"), ("pillow", "Pillow"), ("opencv-python-headless", "OpenCV"), ("pypdfium2", "pypdfium2"),
    ("pydantic", "pydantic"), ("pyyaml", "PyYAML"), ("streamlit", "Streamlit"),
)
OPTIONAL_PACKAGES = (("pytesseract", "pytesseract (OCR)"), ("anthropic", "anthropic (rozpoznawanie przez Claude)"),
                     ("pytest", "pytest (testy)"))


@dataclass
class Check:
    group: str
    name: str
    status: str
    message: str
    hint: str = ""

    def line(self) -> str:
        text = f"{SYMBOLS[self.status]} {self.name}: {self.message}"
        return text + (f"\n         → {self.hint}" if self.hint else "")


def _version(dist: str) -> str | None:
    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return None


def check_python() -> list[Check]:
    version = platform.python_version()
    ok = sys.version_info >= (3, 10)
    return [
        Check("System", "Python", OK if ok else ERROR, f"{version} ({sys.executable})",
              "" if ok else "Wymagany Python 3.10 lub nowszy."),
        Check("System", "System operacyjny", INFO, f"{platform.platform()} ({platform.machine()})"),
    ]


def check_packages() -> list[Check]:
    checks = []
    for dist, label in REQUIRED_PACKAGES:
        v = _version(dist)
        checks.append(Check("Pakiety", label, OK if v else ERROR, v or "brak",
                            "" if v else 'Zainstaluj zależności: pip install -e ".[dev]"'))
    for dist, label in OPTIONAL_PACKAGES:
        v = _version(dist)
        checks.append(Check("Pakiety", label, OK if v else INFO, v or "nie zainstalowano (opcjonalne)"))
    return checks


def check_directories(workspace: Workspace) -> list[Check]:
    checks = []
    for label, path in (("Dane", workspace.data_dir), ("Wyniki", workspace.outputs_dir), ("Logi", workspace.logs_dir)):
        ok = is_writable_dir(path)
        checks.append(Check("Katalogi", label, OK if ok else ERROR, str(path),
                            "" if ok else "Brak prawa zapisu — zmień ścieżkę w configs/app.yaml lub uprawnienia."))
    try:
        free = shutil.disk_usage(workspace.data_dir).free
        level = OK if free > 500 * 1024**2 else WARN
        checks.append(Check("Katalogi", "Wolne miejsce na dysku", level, human_size(free),
                            "" if level == OK else "Zostało mniej niż 500 MB — eksport PDF może się nie udać."))
    except OSError:
        pass
    return checks


def check_database(workspace: Workspace) -> list[Check]:
    from handwriting.core.database import Database

    try:
        db = Database(workspace.db_path)
        db.initialize()
        result = db.query_one("PRAGMA integrity_check")[0]
        profiles = db.query_one("SELECT COUNT(*) FROM profiles")[0]
        glyphs = db.query_one("SELECT COUNT(*) FROM glyphs WHERE status = 'approved'")[0]
    except Exception as exc:
        return [Check("Baza", "SQLite", ERROR, str(exc), "Sprawdź plik bazy (docs/TROUBLESHOOTING.md).")]
    return [Check("Baza", "SQLite", OK if result == "ok" else ERROR, f"{workspace.db_path} (integralność: {result})"),
            Check("Baza", "Zawartość", INFO, f"profile: {profiles}, zatwierdzone glify: {glyphs}")]


def check_fonts() -> list[Check]:
    from handwriting.generation.font_fallback import find_font

    font = find_font()
    if font:
        return [Check("Inne", "Czcionka zastępcza", OK, font)]
    return [Check("Inne", "Czcionka zastępcza", WARN, "nie znaleziono czcionki TTF z polskimi znakami",
                  "Ustaw zmienną HANDWRITING_FALLBACK_FONT na ścieżkę do pliku .ttf.")]


def check_tesseract() -> list[Check]:
    exe = shutil.which("tesseract")
    if exe is None:
        return [Check("Inne", "Tesseract OCR", INFO, "nie znaleziono (opcjonalny — tylko do CER/WER)")]
    try:
        import subprocess

        out = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=10)
        langs = out.stdout.split()
        return [Check("Inne", "Tesseract OCR", OK if "pol" in langs else WARN, exe,
                      "" if "pol" in langs else "Brak danych języka polskiego (pol.traineddata).")]
    except Exception as exc:  # pragma: no cover
        return [Check("Inne", "Tesseract OCR", WARN, str(exc))]


def run_diagnostics(config: AppConfig | None = None, root: Path | None = None) -> list[Check]:
    """All checks; never raises."""
    root = root or project_root()
    checks = check_python() + check_packages()
    try:
        workspace = Workspace(config or AppConfig(), root).ensure()
    except Exception as exc:
        return checks + [Check("Katalogi", "Workspace", ERROR, str(exc))]
    for fn in (lambda: check_directories(workspace),
               lambda: check_database(workspace), check_fonts, check_tesseract):
        try:
            checks.extend(fn())
        except Exception as exc:  # a failing check must not hide the others
            checks.append(Check("Inne", getattr(fn, "__name__", "test"), ERROR, f"{type(exc).__name__}: {exc}"))
    return checks


def format_report(checks: list[Check]) -> str:
    title = "Diagnostyka AI-hand-writing"
    lines = [title, "=" * len(title)]
    group = None
    for check in checks:
        if check.group != group:
            group = check.group
            lines.append(f"\n{group}")
        lines.append("  " + check.line())
    errors = sum(c.status == ERROR for c in checks)
    warnings = sum(c.status == WARN for c in checks)
    lines.append(f"\nPodsumowanie: błędy {errors}, ostrzeżenia {warnings}.")
    return "\n".join(lines)
