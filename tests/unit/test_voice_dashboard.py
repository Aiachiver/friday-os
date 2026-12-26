"""Voice state and local speech regressions without a microphone or sound card."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.gui.voice_state import VoiceState
from app.voice.tts.piper_engine import ENGLISH_VOICE, HINDI_VOICE, PiperTTSEngine, neural_voice_available


class VoiceStateTests(unittest.TestCase):
    def test_full_voice_turn(self):
        state = VoiceState(True)
        for event, expected in [
            ("LISTENING_STARTED", "listening"),
            ("LISTENING_STOPPED", "transcribing"),
            ("THINKING_STARTED", "thinking"),
            ("TRANSCRIPT_READY", "thinking"),
            ("SPEAKING_STARTED", "speaking"),
            ("SPEAKING_FINISHED", "thinking"),
            ("THINKING_FINISHED", "idle"),
        ]:
            state.apply(event)
            self.assertEqual(state.phase, expected)

    def test_no_speech_does_not_leave_dashboard_busy(self):
        state = VoiceState(True)
        for event in ["LISTENING_STARTED", "LISTENING_STOPPED", "TRANSCRIPT_EMPTY"]:
            state.apply(event)
        self.assertEqual(state.phase, "idle")

    def test_failed_transcription_resets(self):
        state = VoiceState(True)
        state.apply("LISTENING_STARTED")
        state.apply("LISTENING_STOPPED")
        state.apply("TRANSCRIPT_FAILED")
        self.assertEqual(state.phase, "idle")

    def test_engine_error_keeps_text_mode_available(self):
        state = VoiceState(True)
        state.apply("LISTENING_STARTED")
        state.apply("VOICE_ENGINE_ERROR")
        self.assertEqual(state.phase, "disabled")
        state.apply("THINKING_STARTED")
        self.assertEqual(state.phase, "thinking")
        state.apply("THINKING_FINISHED")
        self.assertEqual(state.phase, "disabled")

    def test_finished_thinking_does_not_override_active_speech(self):
        state = VoiceState(True)
        state.apply("THINKING_STARTED")
        state.apply("SPEAKING_STARTED")
        state.apply("THINKING_FINISHED")
        self.assertEqual(state.phase, "speaking")
        state.apply("SPEAKING_FINISHED")
        self.assertEqual(state.phase, "idle")


class NeuralVoiceTests(unittest.IsolatedAsyncioTestCase):
    def test_requires_both_model_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / f"{ENGLISH_VOICE}.onnx").touch()
            with patch("app.voice.tts.piper_engine.importlib.util.find_spec", return_value=True):
                self.assertFalse(neural_voice_available(root))
                (root / f"{ENGLISH_VOICE}.onnx.json").touch()
                self.assertTrue(neural_voice_available(root))

    def test_optional_hindi_model_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = PiperTTSEngine(root)
            self.assertEqual(engine._choose_model("नमस्ते"), ENGLISH_VOICE)
            (root / f"{HINDI_VOICE}.onnx").touch()
            (root / f"{HINDI_VOICE}.onnx.json").touch()
            self.assertEqual(engine._choose_model("नमस्ते"), HINDI_VOICE)
            self.assertEqual(engine._choose_model("Hello"), ENGLISH_VOICE)

    async def test_cached_model_and_in_memory_pcm(self):
        chunk = SimpleNamespace(sample_rate=100, sample_channels=1, audio_int16_bytes=b"\x01\x02")
        voice = MagicMock()
        voice.synthesize.side_effect = lambda *args, **kwargs: iter([chunk, chunk])
        piper = MagicMock()
        piper.PiperVoice.load.return_value = voice
        sd = MagicMock()
        stream = sd.RawOutputStream.return_value.__enter__.return_value
        with tempfile.TemporaryDirectory() as tmp:
            engine = PiperTTSEngine(Path(tmp))
            with patch("app.voice.tts.piper_engine.importlib.import_module", side_effect=[piper, sd, piper, sd]):
                await engine.speak("Private test")
                await engine.speak("Another private test")
        piper.PiperVoice.load.assert_called_once()
        self.assertEqual(voice.synthesize.call_count, 2)
        self.assertEqual(stream.write.call_count, 6)
        self.assertEqual(stream.write.call_args_list[0].args[0], chunk.audio_int16_bytes)


if __name__ == "__main__":
    unittest.main()
