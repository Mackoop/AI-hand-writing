"""Deterministic seeding helpers."""

from __future__ import annotations

import hashlib
import os
import random

import numpy as np


def seed_everything(seed: int) -> None:
    """Seed ``random`` and NumPy."""
    random.seed(seed)
    np.random.seed(seed % (2**32))
    os.environ["PYTHONHASHSEED"] = str(seed)


def derive_seed(base: int, *keys: object) -> int:
    """Derive a stable 31-bit seed from a base seed and arbitrary keys.

    Used so that e.g. regenerating one line (new key) does not change others.
    """
    payload = "|".join([str(base), *map(str, keys)]).encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:4], "little") & 0x7FFFFFFF


def make_rng(base: int, *keys: object) -> np.random.Generator:
    """Return a NumPy generator seeded with :func:`derive_seed`."""
    return np.random.default_rng(derive_seed(base, *keys))
