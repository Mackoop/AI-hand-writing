"""Handwriting profiles (independent writers/styles).

A profile owns: imported scans, pages, line/word samples, the glyph library
and its settings. All of them are stored under profile-specific directories
and rows tagged with the profile id, so profiles never mix their data.
"""

from __future__ import annotations

import json
import logging
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ConfigDict, Field

from handwriting.core.config import StrictModel
from handwriting.core.database import Database, utcnow
from handwriting.core.errors import ProfileError, ProfileNotFoundError
from handwriting.core.paths import Workspace
from handwriting.utils.fs import slugify

log = logging.getLogger(__name__)


class ProfileSettings(StrictModel):
    """Per-profile settings persisted as JSON in the ``profiles`` table."""

    # tolerant: profiles created by older versions may carry settings that no longer exist
    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    generation: dict[str, Any] = Field(default_factory=dict)


@dataclass
class Profile:
    """A handwriting profile."""

    id: str
    name: str
    description: str = ""
    settings: ProfileSettings = field(default_factory=ProfileSettings)
    created_at: str = ""
    updated_at: str = ""


def _row_to_profile(row: Any) -> Profile:
    try:
        settings = ProfileSettings.model_validate(json.loads(row["settings_json"] or "{}"))
    except Exception:  # corrupted settings must not make the profile unusable
        log.warning("Niepoprawne ustawienia profilu %s — używam domyślnych", row["id"])
        settings = ProfileSettings()
    return Profile(row["id"], row["name"], row["description"], settings, row["created_at"], row["updated_at"])


class ProfileManager:
    """CRUD operations for profiles."""

    def __init__(self, db: Database, workspace: Workspace) -> None:
        self.db = db
        self.workspace = workspace

    def list(self) -> list[Profile]:
        rows = self.db.query("SELECT * FROM profiles ORDER BY name COLLATE NOCASE")
        return [_row_to_profile(r) for r in rows]

    def get(self, profile_id: str) -> Profile:
        row = self.db.query_one("SELECT * FROM profiles WHERE id = ?", (profile_id,))
        if row is None:
            raise ProfileNotFoundError(f"Profil „{profile_id}” nie istnieje.",
                                       hint="Utwórz profil: python -m handwriting.cli profile create \"Nazwa\"")
        return _row_to_profile(row)

    def exists(self, profile_id: str) -> bool:
        return self.db.query_one("SELECT 1 FROM profiles WHERE id = ?", (profile_id,)) is not None

    def find(self, id_or_name: str) -> Profile:
        """Find a profile by id or (case-insensitive) name."""
        row = self.db.query_one(
            "SELECT * FROM profiles WHERE id = ? OR name = ? COLLATE NOCASE", (id_or_name, id_or_name)
        )
        if row is None:
            row = self.db.query_one("SELECT * FROM profiles WHERE id = ?", (slugify(id_or_name),))
        if row is None:
            raise ProfileNotFoundError(f"Nie znaleziono profilu „{id_or_name}”.")
        return _row_to_profile(row)

    def create(self, name: str, description: str = "", profile_id: str | None = None) -> Profile:
        """Create a profile with its directory tree.

        Raises:
            ProfileError: empty or duplicate name.
        """
        name = name.strip()
        if not name:
            raise ProfileError("Nazwa profilu nie może być pusta.")
        if self.db.query_one("SELECT 1 FROM profiles WHERE name = ? COLLATE NOCASE", (name,)):
            raise ProfileError(f"Profil o nazwie „{name}” już istnieje.")
        base = slugify(profile_id or name)
        candidate, n = base, 2
        while self.exists(candidate):
            candidate, n = f"{base}_{n}", n + 1
        now = utcnow()
        self.db.insert("profiles", {
            "id": candidate, "name": name, "description": description,
            "settings_json": ProfileSettings().model_dump_json(), "created_at": now, "updated_at": now,
        })
        self.workspace.profile_paths(candidate).ensure()
        log.info("Utworzono profil %s", candidate)
        return self.get(candidate)

    def rename(self, profile_id: str, new_name: str) -> Profile:
        """Change the display name (the id and directories stay the same)."""
        new_name = new_name.strip()
        if not new_name:
            raise ProfileError("Nazwa profilu nie może być pusta.")
        self.get(profile_id)
        clash = self.db.query_one(
            "SELECT id FROM profiles WHERE name = ? COLLATE NOCASE AND id <> ?", (new_name, profile_id)
        )
        if clash:
            raise ProfileError(f"Profil o nazwie „{new_name}” już istnieje.")
        self.db.update("profiles", profile_id, {"name": new_name, "updated_at": utcnow()})
        return self.get(profile_id)

    def update(self, profile_id: str, description: str | None = None,
               settings: ProfileSettings | None = None) -> Profile:
        values: dict[str, Any] = {"updated_at": utcnow()}
        if description is not None:
            values["description"] = description
        if settings is not None:
            values["settings_json"] = settings.model_dump_json()
        self.get(profile_id)
        self.db.update("profiles", profile_id, values)
        return self.get(profile_id)

    def update_settings(self, profile_id: str, **changes: Any) -> Profile:
        """Patch selected fields of :class:`ProfileSettings`."""
        profile = self.get(profile_id)
        data = profile.settings.model_dump()
        data.update(changes)
        return self.update(profile_id, settings=ProfileSettings.model_validate(data))

    def delete(self, profile_id: str, permanent: bool = False) -> Path | None:
        """Delete a profile.

        By default the profile's files (scans, samples, glyphs, exports)
        are moved to ``data/trash/<id>_<timestamp>`` instead of being removed,
        so an accidental deletion does not destroy original scans.

        Returns:
            Trash directory (or ``None`` when ``permanent``).
        """
        self.get(profile_id)
        dirs = [
            self.workspace.profile_paths(profile_id).root,
            self.workspace.profile_outputs_dir(profile_id),
        ]
        trash: Path | None = None
        if not permanent:
            trash = self.workspace.trash_dir / f"{profile_id}_{time.strftime('%Y%m%d_%H%M%S')}"
            trash.mkdir(parents=True, exist_ok=True)
        for label, directory in zip(("data", "outputs"), dirs):
            if not directory.exists():
                continue
            if permanent:
                shutil.rmtree(directory, ignore_errors=True)
            else:
                shutil.move(str(directory), str(trash / label))
        self.db.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        log.info("Usunięto profil %s (permanent=%s)", profile_id, permanent)
        return trash
