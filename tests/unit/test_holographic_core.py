"""Pure logic regressions for the new visual modes and measured audio envelope."""

from __future__ import annotations

import math
import unittest

import numpy as np

from app.gui.orb_motion import BINS, OrbMotion, polar
from app.voice.meter import microphone_envelope


class MicrophoneEnvelopeTests(unittest.TestCase):
    def test_silence_is_flat(self) -> None:
        self.assertEqual(microphone_envelope(np.zeros(4800, dtype=np.int16)), (0.0,) * BINS)

    def test_short_or_empty_frame_has_fixed_size(self) -> None:
        self.assertEqual(len(microphone_envelope(np.array([100], dtype=np.int16))), BINS)
        self.assertEqual(microphone_envelope(np.array([], dtype=np.int16)), (0.0,) * BINS)

    def test_envelope_follows_the_measured_signal(self) -> None:
        frame = np.concatenate((np.zeros(2400, dtype=np.int16), np.full(2400, 4096, dtype=np.int16)))
        levels = microphone_envelope(frame)
        self.assertTrue(all(level == 0.0 for level in levels[:12]))
        self.assertTrue(all(level == 1.0 for level in levels[12:]))

    def test_bounded_for_signed_pcm(self) -> None:
        levels = microphone_envelope(np.full(600, -32768, dtype=np.int16))
        self.assertTrue(all(0.0 <= level <= 1.0 for level in levels))


class MotionTests(unittest.TestCase):
    def test_processing_has_faster_orbit_than_idle(self) -> None:
        motion = OrbMotion()
        motion.advance(0.05)
        idle_delta = motion.outer_angle
        motion.set_phase("thinking")
        motion.advance(0.05)
        self.assertGreater(motion.outer_angle - idle_delta, idle_delta)

    def test_disabled_stops_rotation(self) -> None:
        motion = OrbMotion()
        motion.advance(0.1)
        motion.set_phase("disabled")
        previous = motion.outer_angle
        motion.advance(0.1)
        self.assertAlmostEqual(motion.outer_angle, previous)

    def test_only_listening_accepts_microphone_data(self) -> None:
        motion = OrbMotion()
        motion.set_audio(1.0, (1.0,) * BINS, immediate=True)
        self.assertEqual(motion.level, 0)
        motion.set_phase("listening")
        motion.set_audio(0.7, (0.2,) * BINS, immediate=True)
        self.assertEqual(motion.envelope, (0.2,) * BINS)
        motion.set_phase("thinking")
        self.assertEqual(motion.level, 0)
        self.assertEqual(motion.envelope, (0.0,) * BINS)

    def test_stale_meter_fades(self) -> None:
        motion = OrbMotion()
        motion.set_phase("listening")
        motion.set_audio(0.9, (0.7,) * BINS, immediate=True)
        for _ in range(25):
            motion.advance(0.1)
        self.assertLess(motion.level, 0.01)
        self.assertLess(max(motion.envelope), 0.01)

    def test_bad_values_are_bounded(self) -> None:
        motion = OrbMotion()
        motion.set_phase("listening")
        motion.set_audio(math.nan, (math.inf, -1.0, 10.0) * 8, immediate=True)
        self.assertEqual(motion.level, 0)
        self.assertEqual(motion.envelope[:3], (0.0, 0.0, 1.0))

    def test_radial_geometry(self) -> None:
        x, y = polar(10.0, 90.0)
        self.assertAlmostEqual(x, 0.0)
        self.assertAlmostEqual(y, 10.0)


if __name__ == "__main__":
    unittest.main()
