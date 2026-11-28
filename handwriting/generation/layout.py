"""Page geometry, layout data structures and controlled natural variation."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from handwriting.core.config import PageSettings, VariationSettings
from handwriting.core.ink import InkImage


@dataclass(frozen=True)
class PageGeometry:
    """Pixel geometry of a page derived from :class:`PageSettings`."""

    dpi: int
    px_per_mm: float
    width_px: int
    height_px: int
    margin_left: float
    margin_right: float
    margin_top: float
    margin_bottom: float
    text_width: float
    line_pitch: float
    x_height: float
    first_baseline: float
    grid_px: float
    snap_to_lines: bool

    @property
    def content_left(self) -> float:
        return self.margin_left

    @property
    def content_right(self) -> float:
        return self.margin_left + self.text_width

    @property
    def content_bottom(self) -> float:
        return self.height_px - self.margin_bottom

    @classmethod
    def from_settings(cls, s: PageSettings) -> "PageGeometry":
        w_mm, h_mm = s.size_mm()
        ppm = s.dpi / 25.4
        width_px, height_px = int(round(w_mm * ppm)), int(round(h_mm * ppm))
        content_w = (w_mm - s.margin_left_mm - s.margin_right_mm) * ppm
        if s.max_text_width_mm:
            content_w = min(content_w, s.max_text_width_mm * ppm)
        pitch = s.line_height_mm * s.line_spacing * ppm
        grid = s.grid_size_mm * ppm
        top = s.margin_top_mm * ppm
        first = top + pitch * 0.8
        if s.paper == "grid":
            pitch = max(grid, round(pitch / grid) * grid)
            first = math.ceil(first / grid) * grid
        return cls(
            dpi=s.dpi, px_per_mm=ppm, width_px=width_px, height_px=height_px,
            margin_left=s.margin_left_mm * ppm, margin_right=s.margin_right_mm * ppm,
            margin_top=top, margin_bottom=s.margin_bottom_mm * ppm, text_width=content_w,
            line_pitch=pitch, x_height=s.x_height_mm * ppm, first_baseline=first, grid_px=grid,
            snap_to_lines=s.paper in ("lined", "grid"),
        )

    def baseline_at(self, slot: float) -> float:
        """Baseline y (px) of a (possibly fractional) line slot."""
        return self.first_baseline + slot * self.line_pitch

    def fits(self, slot: float, descent: float = 0.0) -> bool:
        return self.baseline_at(slot) + descent * 0.5 <= self.content_bottom

    def normalize_slot(self, slot: float) -> float:
        """Round slot positions up to ruled lines on lined/grid paper."""
        return math.ceil(slot - 1e-6) if self.snap_to_lines else slot


# ------------------------------------------------------------------ structures


@dataclass
class Token:
    """A unit placed on a line: a word, an inline formula or a list marker."""

    kind: str  # word | math | marker | rule
    text: str
    seed: int
    scale: float = 1.0
    ink: InkImage | None = None
    display: bool = False  # display-style formula (block math)
    warnings: list[str] = field(default_factory=list)
    glued: bool = False  # written right after the previous token without a space ("$g$," or "$n$-ty")


@dataclass
class PlacedToken:
    token: Token
    x: float
    dy: float = 0.0
    gap_after: float = 0.0


@dataclass
class LayoutLine:
    """A laid-out line of handwriting on a page."""

    id: str
    block_index: int
    kind: str  # text | heading | math_block | rule
    tokens: list[PlacedToken]
    x_start: float
    max_width: float
    baseline_y: float
    align: str = "left"
    angle_deg: float = 0.0
    drift_phase: tuple[float, float] = (0.0, 0.0)
    regen: int = 0
    underline: bool = False

    def text(self) -> str:
        return " ".join(t.token.text if t.token.kind != "math" else f"${t.token.text}$" for t in self.tokens
                        if t.token.kind in ("word", "math"))


@dataclass
class ComposedPage:
    index: int
    lines: list[LayoutLine] = field(default_factory=list)


@dataclass
class ComposedDocument:
    """Result of composing a note: pages with laid out lines."""

    pages: list[ComposedPage]
    page_settings: PageSettings
    variation: VariationSettings
    seed: int
    backend: str
    warnings: list[str] = field(default_factory=list)

    @property
    def geometry(self) -> PageGeometry:
        return PageGeometry.from_settings(self.page_settings)

    def all_warnings(self) -> list[str]:
        seen: dict[str, None] = dict.fromkeys(self.warnings)
        for page in self.pages:
            for line in page.lines:
                for placed in line.tokens:
                    for w in placed.token.warnings + (placed.token.ink.warnings if placed.token.ink else []):
                        seen.setdefault(w, None)
        return list(seen)


# ------------------------------------------------------------------- variation


class LineVariation:
    """Smooth, bounded randomness applied to a line (drift, tilt, spacing)."""

    def __init__(self, settings: VariationSettings, geometry: PageGeometry, rng: np.random.Generator) -> None:
        # Switched-off effects have amount 0, but their random values are still drawn:
        # switching one effect never changes how the others look.
        self.s = settings.effective()
        self.g = geometry
        self.rng = rng
        angle = self.s.line_angle_deg
        self.angle = float(np.clip(rng.standard_normal() * angle / 2, -angle, angle))
        self.phase = (float(rng.uniform(0, 2 * math.pi)), float(rng.uniform(0, 2 * math.pi)))
        self.ragged = float(rng.uniform(0, 1)) * self.s.line_end_raggedness_mm * geometry.px_per_mm

    def drift(self, x_rel: float, width: float) -> float:
        """Vertical offset (px) at horizontal position ``x_rel`` from the line start."""
        return baseline_offset(self.angle, self.phase, self.s.baseline_drift_mm * self.g.px_per_mm, width, x_rel)

    def word_gap(self, base_gap: float) -> float:
        factor = 1.0 + float(np.clip(self.rng.standard_normal() * self.s.word_spacing_jitter, -0.45, 0.6))
        return base_gap * factor


def baseline_offset(angle_deg: float, phase: tuple[float, float], amplitude: float, width: float,
                    x_rel: float) -> float:
    """Line tilt plus a smooth two-frequency wave (baseline drift)."""
    width = max(width, 1.0)
    tilt = math.tan(math.radians(angle_deg)) * x_rel
    wave = (0.6 * math.sin(2 * math.pi * x_rel / (1.1 * width) + phase[0])
            + 0.4 * math.sin(2 * math.pi * x_rel / (0.33 * width) + phase[1]))
    return tilt + amplitude * wave


def drift_for(line: LayoutLine, settings: VariationSettings, geometry: PageGeometry, x_rel: float) -> float:
    """Recompute the drift of an existing line (used after regeneration)."""
    drift_mm = settings.effective().baseline_drift_mm
    return baseline_offset(line.angle_deg, line.drift_phase, drift_mm * geometry.px_per_mm, line.max_width, x_rel)
