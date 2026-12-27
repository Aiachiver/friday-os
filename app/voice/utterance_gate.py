"""Endpointing for a voice command: wait for speech, then wait for its ending."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class UtteranceGate:
    start_timeout: float = 8.0
    end_silence: float = 1.8
    max_duration: float = 30.0
    noise_floor: float = 0.001
    sensitivity: float = 0.004
    speech_seen: bool = False
    elapsed: float = 0.0
    silent_for: float = 0.0

    @property
    def threshold(self) -> float:
        # A quiet mic should not need to reach the old fixed 2% RMS level.
        # Raise the threshold for steady background noise, within limits.
        return max(0.002, min(0.075, max(self.sensitivity, self.noise_floor * 1.8 + 0.001)))

    def feed(self, rms: float, seconds: float) -> str | None:
        self.elapsed += max(0.0, seconds)
        rms = max(0.0, rms) if math.isfinite(rms) else 0.0
        limit = self.threshold * (0.72 if self.speech_seen else 1.0)
        if rms >= limit:
            self.speech_seen = True
            self.silent_for = 0.0
        elif self.speech_seen:
            self.silent_for += seconds

        if self.elapsed >= self.max_duration:
            return "complete" if self.speech_seen else "no_speech"
        if self.speech_seen and self.silent_for >= self.end_silence:
            return "complete"
        if not self.speech_seen and self.elapsed >= self.start_timeout:
            return "no_speech"
        return None
