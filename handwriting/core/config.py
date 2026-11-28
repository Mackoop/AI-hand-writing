"""Validated configuration models (Pydantic) and YAML loading.

Configuration files:

* ``configs/app.yaml`` — paths, UI and transcription (application settings),
* ``configs/local.yaml`` — user overrides written by the *Ustawienia* screen
  (not versioned),
* ``configs/data.yaml`` — data preparation (``cli prepare``),
* ``configs/generate.yaml`` — page layout / generation defaults.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Literal, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from handwriting.core.errors import ConfigError


class StrictModel(BaseModel):
    """Base model: unknown keys are errors (catches typos in YAML)."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, populate_by_name=True)


# --------------------------------------------------------------------------- app


class PathsConfig(StrictModel):
    """Directories (relative paths are resolved against the project root)."""

    data_dir: str = "data"
    outputs_dir: str = "outputs"
    logs_dir: str = "logs"
    cache_dir: str = ".cache"


class UiConfig(StrictModel):
    last_profile: str | None = None
    preview_max_width: int = Field(900, ge=200, le=4000)
    # set by "Już dałem gwiazdkę" — the start-up request is not shown again (the sidebar link stays)
    star_acknowledged: bool = False


class TranscriptionConfig(StrictModel):
    """Automatic transcription of lines with Claude (off by default).

    The only feature that sends data outside this computer: images of the lines
    the user asks to transcribe go to the Anthropic API. ``api_key`` is stored in
    ``configs/local.yaml`` (not versioned); when empty, the SDK uses
    ``ANTHROPIC_API_KEY`` or an ``ant auth login`` profile.
    """

    enabled: bool = False
    api_key: str | None = None
    model: Literal["claude-opus-5", "claude-sonnet-5"] = "claude-opus-5"
    effort: Literal["low", "medium", "high"] = "medium"
    parallel_requests: int = Field(4, ge=1, le=16)


class AppConfig(StrictModel):
    """Top-level application configuration."""

    paths: PathsConfig = Field(default_factory=PathsConfig)
    ui: UiConfig = Field(default_factory=UiConfig)
    transcription: TranscriptionConfig = Field(default_factory=TranscriptionConfig)


# -------------------------------------------------------------------------- data


class ImportSettings(StrictModel):
    pdf_dpi: int = Field(300, ge=72, le=1200)
    recursive: bool = True
    max_file_size_mb: int = Field(300, ge=1, le=4096)


class PreprocessSettings(StrictModel):
    """Page preprocessing options (see :mod:`handwriting.data.preprocessing`)."""

    auto_orient: bool = True
    rotation: Literal[0, 90, 180, 270] = 0
    deskew: bool = True
    max_skew_deg: float = Field(8.0, ge=0.0, le=30.0)
    perspective: Literal["auto", "off"] = "auto"
    normalize_contrast: bool = True
    denoise: bool = True
    denoise_strength: int = Field(5, ge=0, le=30)
    remove_ruled_lines: bool = False
    ruled_line_mode: Literal["horizontal", "grid"] = "horizontal"
    detect_text_area: bool = True


class SegmentationSettings(StrictModel):
    min_line_height_px: int = Field(10, ge=2, le=500)
    line_padding_px: int = Field(6, ge=0, le=100)
    min_component_area: int = Field(8, ge=0, le=5000)
    split_words: bool = True
    word_gap_factor: float = Field(0.45, gt=0.0, le=5.0)


class DataConfig(StrictModel):
    """Configuration of ``cli prepare``."""

    profile: str
    inputs: list[str] = Field(default_factory=list)
    kind: Literal["auto", "notes", "template_sheet"] = "auto"
    importing: ImportSettings = Field(default_factory=ImportSettings, alias="import")
    preprocessing: PreprocessSettings = Field(default_factory=PreprocessSettings)
    segmentation: SegmentationSettings = Field(default_factory=SegmentationSettings)


# -------------------------------------------------------------------- generation

PAGE_SIZES_MM: dict[str, tuple[float, float]] = {"A4": (210.0, 297.0), "A5": (148.0, 210.0)}


class PageSettings(StrictModel):
    """Physical page and paper parameters."""

    size: Literal["A4", "A5", "custom"] = "A4"
    width_mm: float = Field(210.0, ge=30.0, le=2000.0)
    height_mm: float = Field(297.0, ge=30.0, le=2000.0)
    orientation: Literal["portrait", "landscape"] = "portrait"
    dpi: int = Field(200, ge=72, le=600)
    margin_top_mm: float = Field(20.0, ge=0.0)
    margin_bottom_mm: float = Field(18.0, ge=0.0)
    margin_left_mm: float = Field(22.0, ge=0.0)
    margin_right_mm: float = Field(15.0, ge=0.0)
    line_height_mm: float = Field(8.0, ge=2.0, le=100.0)
    x_height_mm: float = Field(2.4, ge=0.5, le=30.0)
    line_spacing: float = Field(1.0, ge=0.5, le=4.0)
    max_text_width_mm: float | None = Field(None, gt=10.0)
    paper: Literal["white", "lined", "grid"] = "white"
    paper_color: str = "#fdfcf8"
    ink_color: str = "#1b2a6b"
    line_color: str = "#a8c3dc"
    grid_size_mm: float = Field(5.0, ge=2.0, le=30.0)
    margin_line: bool = False
    margin_line_color: str = "#e28c8c"
    paragraph_spacing: float = Field(0.5, ge=0.0, le=5.0)
    list_indent_mm: float = Field(6.0, ge=0.0, le=50.0)
    star_footer: bool = Field(True, description="Stopka na każdej stronie: informacja o projekcie i prośba o gwiazdkę.")

    @field_validator("paper_color", "ink_color", "line_color", "margin_line_color")
    @classmethod
    def _check_color(cls, value: str) -> str:
        if not re.fullmatch(r"#?[0-9a-fA-F]{6}", value.strip()):
            raise ValueError("kolor musi mieć format #RRGGBB")
        return value if value.startswith("#") else f"#{value}"

    def size_mm(self) -> tuple[float, float]:
        """Page (width, height) in millimetres after applying orientation."""
        w, h = PAGE_SIZES_MM.get(self.size, (self.width_mm, self.height_mm))
        if self.size == "custom":
            w, h = self.width_mm, self.height_mm
        if self.orientation == "landscape":
            w, h = max(w, h), min(w, h)
        else:
            w, h = min(w, h), max(w, h)
        return w, h

    @model_validator(mode="after")
    def _check_margins(self) -> "PageSettings":
        w, h = self.size_mm()
        if self.margin_left_mm + self.margin_right_mm >= w - 10:
            raise ValueError("marginesy lewy+prawy są większe niż szerokość strony")
        if self.margin_top_mm + self.margin_bottom_mm >= h - 10:
            raise ValueError("marginesy górny+dolny są większe niż wysokość strony")
        if self.x_height_mm * 2.2 > self.line_height_mm * self.line_spacing * 1.6:
            raise ValueError("pismo jest za duże względem wysokości linii (zwiększ line_height_mm)")
        return self


class VariationSettings(StrictModel):
    """Controlled natural variability of the layout (kept deliberately small).

    ``enabled`` switches all of it at once; every effect also has its own
    switch (``*_on``), so its amount is kept while it is switched off.
    """

    enabled: bool = True
    baseline_drift_on: bool = True
    baseline_drift_mm: float = Field(0.45, ge=0.0, le=5.0)
    line_angle_on: bool = True
    line_angle_deg: float = Field(0.35, ge=0.0, le=5.0)
    word_spacing_on: bool = True
    word_spacing_jitter: float = Field(0.15, ge=0.0, le=1.0)
    slant_on: bool = True
    slant_jitter_deg: float = Field(0.5, ge=0.0, le=15.0)
    size_on: bool = True
    size_jitter: float = Field(0.02, ge=0.0, le=0.3)
    letter_spacing_on: bool = True
    letter_spacing_jitter: float = Field(0.12, ge=0.0, le=1.0)
    line_end_raggedness_on: bool = True
    line_end_raggedness_mm: float = Field(6.0, ge=0.0, le=50.0)
    vertical_on: bool = True
    vertical_jitter: float = Field(0.024, ge=0.0, le=0.3, description="Względem x-height.")
    warp_on: bool = Field(False, description="Odkształcenie liter (siła: glyph.elastic_warp); domyślnie wyłączone.")

    def is_on(self, switch: str) -> bool:
        """Whether one effect (``<name>_on``) is active, taking the main switch into account."""
        return self.enabled and bool(getattr(self, switch))

    def effective(self) -> "VariationSettings":
        """Copy in which every switched-off effect has amount 0."""
        values = self.model_dump()
        for switch, amount in VARIATION_EFFECTS.items():
            if not self.is_on(switch):
                values[amount] = 0.0
        return VariationSettings(**values)


# switch → amount of every layout/glyph variation effect (the warp amount lives in GlyphRenderSettings)
VARIATION_EFFECTS = {
    "baseline_drift_on": "baseline_drift_mm",
    "line_angle_on": "line_angle_deg",
    "word_spacing_on": "word_spacing_jitter",
    "slant_on": "slant_jitter_deg",
    "size_on": "size_jitter",
    "letter_spacing_on": "letter_spacing_jitter",
    "line_end_raggedness_on": "line_end_raggedness_mm",
    "vertical_on": "vertical_jitter",
}


class GlyphRenderSettings(StrictModel):
    """Glyph (fallback) backend options."""

    missing_glyph_policy: Literal["font", "placeholder", "skip", "error"] = "font"
    compose_diacritics: bool = True
    letter_spacing: float = Field(0.14, ge=-0.5, le=2.0, description="Odstęp między literami / x-height.")
    word_spacing: float = Field(0.8, ge=0.1, le=5.0, description="Odstęp między słowami / x-height.")
    fallback_font: str | None = None
    harmonize: bool = Field(True, description="Ujednolicenie biblioteki przed składaniem: linia bazowa, skala, "
                                              "grubość kreski, pomijanie odstających wariantów.")
    stroke_normalization: float = Field(0.8, ge=0.0, le=1.0, description="Siła ujednolicania grubości kreski.")
    elastic_warp: float = Field(0.035, ge=0.0, le=0.15, description="Delikatne odkształcenie każdej litery / x-height.")
    ink_texture: float = Field(0.1, ge=0.0, le=0.5, description="Nierównomierność nasycenia tuszu.")


class GenerationConfig(StrictModel):
    """Generation defaults (``configs/generate.yaml``)."""

    profile: str | None = None
    seed: int = 1234
    page: PageSettings = Field(default_factory=PageSettings)
    variation: VariationSettings = Field(default_factory=VariationSettings)
    glyph: GlyphRenderSettings = Field(default_factory=GlyphRenderSettings)


# ----------------------------------------------------------------------- loading

M = TypeVar("M", bound=BaseModel)


def format_validation_error(err: ValidationError) -> list[str]:
    """Human readable list of validation problems."""
    problems = []
    for item in err.errors():
        loc = ".".join(str(p) for p in item.get("loc", ())) or "(root)"
        problems.append(f"{loc}: {item.get('msg', 'niepoprawna wartość')}")
    return problems


def read_yaml(path: str | Path) -> dict[str, Any]:
    """Read a YAML mapping; empty file → ``{}``."""
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"Plik konfiguracji nie istnieje: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Błąd składni YAML w {path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"Plik {path} musi zawierać mapę klucz: wartość na najwyższym poziomie.")
    return data


def validate_config(model: type[M], data: dict[str, Any], source: str = "konfiguracja") -> M:
    """Validate a mapping, converting Pydantic errors to :class:`ConfigError`."""
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        problems = format_validation_error(exc)
        raise ConfigError(
            f"Niepoprawna konfiguracja ({source}):\n" + "\n".join(f"- {p}" for p in problems),
            hint="Popraw wskazane pola w pliku YAML.",
        ) from exc


def load_config(model: type[M], path: str | Path) -> M:
    """Load and validate a YAML file into ``model``."""
    return validate_config(model, read_yaml(path), source=str(path))


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` into a copy of ``base``."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def dump_yaml(data: BaseModel | dict[str, Any]) -> str:
    """Serialize a model/dict to YAML (aliases used, e.g. ``import``)."""
    if isinstance(data, BaseModel):
        data = data.model_dump(mode="json", by_alias=True)
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
