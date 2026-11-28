"""Application context — one place that wires configuration and services.

Both the CLI and the Streamlit app create an :class:`AppContext` with
:func:`load_app_context`; everything else receives services from it.
"""

from __future__ import annotations

import logging
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any

from handwriting.core.config import AppConfig, deep_merge, dump_yaml, read_yaml, validate_config
from handwriting.core.database import Database
from handwriting.core.logging_setup import setup_logging
from handwriting.core.paths import Workspace, project_root
from handwriting.core.profiles import ProfileManager
from handwriting.utils.fs import atomic_write_text

if TYPE_CHECKING:
    from handwriting.data.repository import DataRepository

log = logging.getLogger(__name__)

APP_CONFIG_FILE = "app.yaml"
LOCAL_CONFIG_FILE = "local.yaml"


class AppContext:
    """Container for configuration, workspace and repositories."""

    def __init__(self, config: AppConfig, root: Path | None = None) -> None:
        self.config = config
        self.workspace = Workspace(config, root).ensure()
        self.db = Database(self.workspace.db_path)
        self.db.initialize()

    @cached_property
    def profiles(self) -> ProfileManager:
        return ProfileManager(self.db, self.workspace)

    @cached_property
    def repo(self) -> "DataRepository":
        from handwriting.data.repository import DataRepository

        return DataRepository(self.db, self.workspace)

    def local_config_path(self) -> Path:
        return self.workspace.configs_dir / LOCAL_CONFIG_FILE

    def save_user_settings(self, updates: dict[str, Any]) -> AppConfig:
        """Merge ``updates`` into ``configs/local.yaml`` and reload the config."""
        path = self.local_config_path()
        current = read_yaml(path) if path.exists() else {}
        merged_local = deep_merge(current, updates)
        new_config = validate_config(AppConfig, deep_merge(self.config.model_dump(mode="json"), merged_local),
                                     source=str(path))
        atomic_write_text(path, dump_yaml(merged_local))
        self.config = new_config
        self.workspace = Workspace(new_config, self.workspace.root).ensure()
        return new_config


def load_app_config(root: Path | None = None, config_path: str | Path | None = None) -> AppConfig:
    """Load ``configs/app.yaml`` merged with ``configs/local.yaml`` (if present)."""
    root = root or project_root()
    data: dict[str, Any] = {}
    base = Path(config_path) if config_path else root / "configs" / APP_CONFIG_FILE
    if base.exists():
        data = read_yaml(base)
    local = root / "configs" / LOCAL_CONFIG_FILE
    if local.exists() and config_path is None:
        data = deep_merge(data, read_yaml(local))
    return validate_config(AppConfig, data, source=str(base))


def load_app_context(root: Path | None = None, config_path: str | Path | None = None,
                     log_channel: str = "app") -> AppContext:
    """Create the application context and configure logging."""
    root = root or project_root()
    config = load_app_config(root, config_path)
    ctx = AppContext(config, root)
    setup_logging(ctx.workspace.logs_dir, log_channel)
    return ctx
