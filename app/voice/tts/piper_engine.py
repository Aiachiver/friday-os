"""Optional offline neural speech. Models are installed separately by the user."""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import re
from pathlib import Path
from typing import Any

from app.voice.tts.base import Emotion, TTSEngine

ENGLISH_VOICE = "en_GB-jenny_dioco-medium"
HINDI_VOICE = "hi_IN-priyamvada-medium"

_RATE = {
    Emotion.NORMAL: 0.97,
    Emotion.HAPPY: 0.92,
    Emotion.EXCITED: 0.88,
    Emotion.WARNING: 1.05,
    Emotion.CALM: 1.08,
}


def _has_model(root: Path, name: str) -> bool:
    return (root / f"{name}.onnx").is_file() and (root / f"{name}.onnx.json").is_file()


def neural_voice_available(root: Path) -> bool:
    return _has_model(root, ENGLISH_VOICE) and importlib.util.find_spec("piper_tts") is not None


class PiperTTSEngine(TTSEngine):
    def __init__(self, model_dir: Path) -> None:
        self.model_dir = model_dir
        self._voices: dict[str, Any] = {}
        self._lock = asyncio.Lock()

    def _choose_model(self, text: str) -> str:
        if re.search(r"[\u0900-\u097f]", text) and _has_model(self.model_dir, HINDI_VOICE):
            return HINDI_VOICE
        return ENGLISH_VOICE

    def _speak_blocking(self, text: str, emotion: Emotion) -> None:
        # Only installed models are loaded, never downloaded at runtime.
        piper = importlib.import_module("piper_tts")
        sd = importlib.import_module("sounddevice")
        name = self._choose_model(text)
        if name not in self._voices:
            self._voices[name] = piper.PiperVoice.load(str(self.model_dir / f"{name}.onnx"))
        voice = self._voices[name]
        config = piper.SynthesisConfig(length_scale=_RATE.get(emotion, 0.97), volume=0.9)
        chunks = iter(voice.synthesize(text, syn_config=config))
        first = next(chunks, None)
        if first is None:
            return
        with sd.RawOutputStream(
            samplerate=first.sample_rate, channels=first.sample_channels, dtype="int16"
        ) as stream:
            stream.write(first.audio_int16_bytes)
            pause = b"\x00" * (int(first.sample_rate * 0.12) * first.sample_channels * 2)
            for chunk in chunks:
                stream.write(pause)
                stream.write(chunk.audio_int16_bytes)

    async def speak(self, text: str, emotion: Emotion = Emotion.NORMAL) -> None:
        if not text.strip():
            return
        async with self._lock:
            await asyncio.to_thread(self._speak_blocking, text.strip(), emotion)
