"""Transient audio level measurements; no raw audio leaves the voice pipeline."""

from __future__ import annotations

import numpy as np

METER_BINS = 24


def microphone_envelope(pcm: np.ndarray, bins: int = METER_BINS) -> tuple[float, ...]:
    """Return recent per-window RMS levels, normalized for the visual meter."""
    if bins <= 0:
        raise ValueError("bins must be positive")
    if not pcm.size:
        return (0.0,) * bins
    samples = pcm.astype(np.float32) / 32768.0
    levels = []
    for part in np.array_split(samples, bins):
        level = float(np.sqrt(np.mean(part * part))) if part.size else 0.0
        levels.append(min(1.0, level * 8.0))
    return tuple(levels)
