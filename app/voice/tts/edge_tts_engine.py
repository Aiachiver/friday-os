from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import edge_tts

from app.core.privacy import allows_online_voice
from app.utils.logger import get_logger
from app.voice.audio_io import play_audio_file
from app.voice.tts.base import Emotion, TTSEngine

log = get_logger(__name__)


PROSODY = {
    Emotion.NORMAL: ("+4%", "+5Hz"),
    Emotion.HAPPY: ("+6%", "+12Hz"),
    Emotion.EXCITED: ("+10%", "+16Hz"),
    Emotion.WARNING: ("-8%", "-10Hz"),
    Emotion.CALM: ("-4%", "+2Hz"),
}


class EdgeTTSEngine(TTSEngine):
    def __init__(self, voice: str = "en-IN-NeerjaNeural") -> None:
        self.voice = voice
        self.tmp_dir = Path(tempfile.gettempdir()) / "friday_os_tts"
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

    async def speak(
        self,
        text: str,
        emotion: Emotion = Emotion.NORMAL,
    ) -> None:
        if not allows_online_voice():
            raise PermissionError("Online voice not authorized for this reply.")
        text = text.strip()

        if not text:
            return

        rate, pitch = PROSODY.get(
            emotion,
            PROSODY[Emotion.NORMAL],
        )

        # A random temporary filename avoids deriving names from private text.
        with tempfile.NamedTemporaryFile(suffix=".mp3", dir=self.tmp_dir, delete=False) as temp:
            output = Path(temp.name)

        try:
            tts = edge_tts.Communicate(
                text,
                voice=self.voice,
                rate=rate,
                pitch=pitch,
            )

            await asyncio.wait_for(tts.save(str(output)), timeout=10)

            await asyncio.to_thread(
                play_audio_file,
                output,
            )

        finally:
            try:
                output.unlink(missing_ok=True)
            except OSError:
                log.debug(
                    "Could not remove temporary audio file: {}",
                    output,
                )
