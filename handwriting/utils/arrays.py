"""Small NumPy helpers (1-D filters, smoothing, run detection)."""

from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


def _pad_edge(values: np.ndarray, size: int) -> np.ndarray:
    half = size // 2
    return np.pad(values, (half, size - 1 - half), mode="edge")


def sliding_max(values: np.ndarray, size: int) -> np.ndarray:
    """Centered 1-D maximum filter (edge padding), same length as input."""
    if size <= 1 or values.size == 0:
        return values.copy()
    return sliding_window_view(_pad_edge(values, size), size).max(axis=1)


def sliding_min(values: np.ndarray, size: int) -> np.ndarray:
    """Centered 1-D minimum filter (edge padding), same length as input."""
    if size <= 1 or values.size == 0:
        return values.copy()
    return sliding_window_view(_pad_edge(values, size), size).min(axis=1)


def gaussian_smooth(values: np.ndarray, sigma: float) -> np.ndarray:
    """1-D Gaussian smoothing with reflected borders."""
    if sigma <= 0 or values.size == 0:
        return values.astype(np.float64)
    radius = max(1, int(3 * sigma))
    x = np.arange(-radius, radius + 1)
    kernel = np.exp(-(x**2) / (2 * sigma**2))
    kernel /= kernel.sum()
    padded = np.pad(values.astype(np.float64), radius, mode="reflect" if values.size > radius else "edge")
    return np.convolve(padded, kernel, mode="valid")


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Return ``(start, end)`` (end exclusive) of consecutive ``True`` runs."""
    if mask.size == 0:
        return []
    padded = np.concatenate([[False], mask.astype(bool), [False]])
    diff = np.diff(padded.astype(np.int8))
    starts = np.flatnonzero(diff == 1)
    ends = np.flatnonzero(diff == -1)
    return list(zip(starts.tolist(), ends.tolist()))
