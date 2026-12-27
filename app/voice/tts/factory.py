from __future__ import annotations

from app.core.config import get_settings
from app.core.privacy import allows_online_voice
from app.utils.logger import get_logger
from app.voice.tts.base import Emotion, TTSEngine
from app.voice.tts.edge_tts_engine import EdgeTTSEngine
from app.voice.tts.piper_engine import PiperTTSEngine, neural_voice_available
from app.voice.tts.pyttsx3_engine import Pyttsx3Engine

log = get_logger(__name__)


class FallbackTTSEngine(TTSEngine):
    def __init__(self, primary: TTSEngine, fallback: TTSEngine) -> None:
        self.primary = primary
        self.fallback = fallback

    async def speak(
        self,
        text: str,
        emotion: Emotion = Emotion.NORMAL,
    ) -> None:
        if isinstance(self.primary, EdgeTTSEngine) and not allows_online_voice():
            await self.fallback.speak(text, emotion)
            return
        try:
            await self.primary.speak(text, emotion)
        except Exception:
            log.warning(
                "Primary TTS failed. Using fallback: {}",
                type(self.fallback).__name__,
            )
            await self.fallback.speak(text, emotion)


def build_tts_engine() -> TTSEngine:
    settings = get_settings()

    engine_name = settings.get(
        "voice.tts_engine",
        "edge_tts",
    )
    edge_voice = settings.get(
        "voice.edge_voice",
        "en-IN-NeerjaNeural",
    )

    fallback: TTSEngine = Pyttsx3Engine(
        voice_id=settings.get("voice.offline_voice_id", None),
        base_rate=int(settings.get("voice.offline_voice_rate", 170)),
    )

    if engine_name == "pyttsx3":
        log.info("TTS engine: pyttsx3")
        return fallback

    model_dir = settings.user_data_root / "voices"
    if neural_voice_available(model_dir):
        fallback = FallbackTTSEngine(PiperTTSEngine(model_dir), fallback)
        log.info("Local neural female voice enabled.")
    elif engine_name == "piper":
        log.info("Local neural voice not installed; using Windows speech.")

    if engine_name == "piper":
        return fallback

    if engine_name == "edge_tts":
        log.info(
            "TTS engine: edge_tts (voice={}) with private local fallback",
            edge_voice,
        )

        return FallbackTTSEngine(
            primary=EdgeTTSEngine(voice=edge_voice),
            fallback=fallback,
        )

    raise ValueError(
        f"Unknown voice.tts_engine '{engine_name}'. "
        "Use 'edge_tts', 'piper' or 'pyttsx3'."
    )
