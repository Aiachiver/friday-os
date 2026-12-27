"""Display-only motion and microphone envelope smoothing."""

from __future__ import annotations

import math
from collections.abc import Iterable

BINS = 24

# Degrees per second, outside and inside ring respectively.
RING_SPEEDS = {
    "idle": (6.0, -9.0),
    "listening": (18.0, -26.0),
    "transcribing": (38.0, -48.0),
    "thinking": (62.0, -76.0),
    "speaking": (23.0, -30.0),
    "disabled": (0.0, 0.0),
}


def clamp_level(value: float) -> float:
    return max(0.0, min(1.0, value)) if math.isfinite(value) else 0.0


class OrbMotion:
    """Integrate phase speeds without jumps and expire stale audio samples."""

    def __init__(self) -> None:
        self.phase = "idle"
        self.t = 0.0
        self.outer_angle = 0.0
        self.inner_angle = 0.0
        self.level = 0.0
        self.envelope = (0.0,) * BINS
        self._target_level = 0.0
        self._target_envelope = (0.0,) * BINS
        self._sample_age = 0.0

    def set_phase(self, phase: str) -> None:
        if phase not in RING_SPEEDS:
            return
        if phase != self.phase:
            self.phase = phase
            self.level = self._target_level = 0.0
            self.envelope = self._target_envelope = (0.0,) * BINS
            self._sample_age = 0.0

    def set_audio(self, level: float, envelope: Iterable[float] = (), *, immediate: bool = False) -> None:
        if self.phase != "listening":
            return
        level = clamp_level(level)
        samples = tuple(clamp_level(float(value)) for value in envelope)
        self._target_level = level
        self._target_envelope = (
            samples if len(samples) == BINS else (level,) * BINS
        )
        self._sample_age = 0.0
        if immediate:
            self.level = level
            self.envelope = self._target_envelope

    def advance(self, dt: float) -> None:
        dt = max(0.0, min(dt, 0.1))
        self.t = (self.t + dt) % (math.tau * 120)
        outer_speed, inner_speed = RING_SPEEDS[self.phase]
        self.outer_angle = (self.outer_angle + outer_speed * dt) % 360
        self.inner_angle = (self.inner_angle + inner_speed * dt) % 360
        self._sample_age += dt
        # Avoid leaving the microphone meter moving when frames stop arriving.
        if self._sample_age > 0.8:
            self._target_level = 0.0
            self._target_envelope = (0.0,) * BINS
        blend = 1 - math.exp(-dt * 11)
        self.level += (self._target_level - self.level) * blend
        self.envelope = tuple(
            current + (target - current) * blend
            for current, target in zip(self.envelope, self._target_envelope, strict=True)
        )


def polar(radius: float, angle: float) -> tuple[float, float]:
    radians = math.radians(angle)
    return radius * math.cos(radians), radius * math.sin(radians)
