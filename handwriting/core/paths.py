"""Project root detection and the :class:`Workspace` (all on-disk locations)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from handwriting.core.config import AppConfig
from handwriting.utils.fs import ensure_dir

PACKAGE_DIR = Path(__file__).resolve().parent.parent


def project_root() -> Path:
    """Return the project root directory.

    Order: ``HANDWRITING_HOME`` environment variable, the source checkout that
    contains the package (editable install), current working directory.
    """
    env = os.environ.get("HANDWRITING_HOME")
    if env:
        return Path(env).expanduser().resolve()
    checkout = PACKAGE_DIR.parent
    if (checkout / "pyproject.toml").exists() and (checkout / "configs").exists():
        return checkout
    return Path.cwd().resolve()


@dataclass(frozen=True)
class ProfilePaths:
    """Directories of one handwriting profile. Profiles never share folders."""

    root: Path
    raw: Path
    pages: Path
    lines: Path
    words: Path
    glyphs: Path
    thumbnails: Path
    sheets: Path
    style: Path
    captures: Path

    def ensure(self) -> "ProfilePaths":
        for path in (self.root, self.raw, self.pages, self.lines, self.words, self.glyphs,
                     self.thumbnails, self.sheets, self.style, self.captures):
            ensure_dir(path)
        return self


class Workspace:
    """Resolves every path used by the application from an :class:`AppConfig`.

    Paths stored in the database are relative to :attr:`data_dir` (POSIX
    separators) so the whole ``data`` folder can be moved between machines.
    """

    def __init__(self, config: AppConfig | None = None, root: Path | None = None) -> None:
        self.config = config or AppConfig()
        self.root = (root or project_root()).resolve()

    def _resolve(self, value: str) -> Path:
        path = Path(value).expanduser()
        return path if path.is_absolute() else (self.root / path)

    # ------------------------------------------------------------------ roots
    @property
    def data_dir(self) -> Path:
        return self._resolve(self.config.paths.data_dir)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "handwriting.db"

    @property
    def profiles_dir(self) -> Path:
        return self.data_dir / "profiles"

    @property
    def trash_dir(self) -> Path:
        return self.data_dir / "trash"

    @property
    def sheets_dir(self) -> Path:
        return self.data_dir / "sheets"

    @property
    def outputs_dir(self) -> Path:
        return self._resolve(self.config.paths.outputs_dir)

    @property
    def logs_dir(self) -> Path:
        return self._resolve(self.config.paths.logs_dir)

    @property
    def cache_dir(self) -> Path:
        return self._resolve(self.config.paths.cache_dir)

    @property
    def configs_dir(self) -> Path:
        return self.root / "configs"

    # --------------------------------------------------------------- profiles
    def profile_paths(self, profile_id: str) -> ProfilePaths:
        root = self.profiles_dir / profile_id
        return ProfilePaths(
            root=root,
            raw=root / "raw",
            pages=root / "pages",
            lines=root / "lines",
            words=root / "words",
            glyphs=root / "glyphs",
            thumbnails=root / "thumbnails",
            sheets=root / "sheets",
            style=root / "style",
            captures=root / "captures",
        )

    def profile_outputs_dir(self, profile_id: str) -> Path:
        return self.outputs_dir / profile_id

    # ------------------------------------------------------------ conversions
    def rel(self, path: str | Path) -> str:
        """Store-able path: relative to :attr:`data_dir` when possible."""
        path = Path(path).resolve()
        try:
            return path.relative_to(self.data_dir.resolve()).as_posix()
        except ValueError:
            return path.as_posix()

    def abs(self, stored: str | Path) -> Path:
        """Inverse of :meth:`rel`."""
        path = Path(stored)
        return path if path.is_absolute() else self.data_dir / path

    def ensure(self) -> "Workspace":
        """Create the top-level directories."""
        for path in (self.data_dir, self.profiles_dir, self.outputs_dir, self.logs_dir, self.cache_dir,
                     self.sheets_dir):
            ensure_dir(path)
        return self
