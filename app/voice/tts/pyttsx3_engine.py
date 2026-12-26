from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pyttsx3

from app.utils.logger import get_logger
from app.voice.tts.base import Emotion, TTSEngine

log = get_logger(__name__)


RATE_DELTA = {
    Emotion.NORMAL: 0,
    Emotion.HAPPY: 15,
    Emotion.EXCITED: 30,
    Emotion.WARNING: -15,
    Emotion.CALM: -20,
}


def choose_female_voice(voices: list[Any]) -> str | None:
    """Prefer a female SAPI voice; do not assume every PC has one."""
    preferred = ("neerja", "heera", "zira", "hazel", "susan", "eva", "female")
    for voice in voices:
        label = f"{getattr(voice, 'name', '')} {getattr(voice, 'id', '')}".casefold()
        if str(getattr(voice, "gender", "")).casefold() == "female" or any(
            name in label for name in preferred
        ):
            return str(voice.id)
    return None


class Pyttsx3Engine(TTSEngine):
    def __init__(
        self,
        voice_id: str | None = None,
        base_rate: int = 170,
    ) -> None:
        self.voice_id = voice_id
        self.base_rate = base_rate
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="friday-local-tts")
        self._engine: Any = None

    def _speak_blocking(
        self,
        text: str,
        emotion: Emotion,
    ) -> None:
        # Creating SAPI on one dedicated worker avoids COM thread hopping.
        if self._engine is None:
            self._engine = pyttsx3.init()
            selected = self.voice_id or choose_female_voice(self._engine.getProperty("voices"))
            if selected:
                self._engine.setProperty("voice", selected)
            else:
                log.info("No female offline voice installed; using the Windows default.")
        engine = self._engine
        try:
            engine.setProperty("rate", self.base_rate + RATE_DELTA.get(emotion, 0))
            engine.say(text)
            engine.runAndWait()
        except Exception:
            engine.stop()
            self._engine = None
            raise

    async def speak(
        self,
        text: str,
        emotion: Emotion = Emotion.NORMAL,
    ) -> None:
        text = text.strip()

        if not text:
            return

        await asyncio.get_running_loop().run_in_executor(
            self._worker, self._speak_blocking, text, emotion
        )

    @staticmethod
    def list_voices() -> list[dict[str, Any]]:
        engine = pyttsx3.init()

        try:
            return [
                {
                    "id": voice.id,
                    "name": voice.name,
                    "languages": voice.languages,
                }
                for voice in engine.getProperty("voices")
            ]
        finally:
            engine.stop()
