from __future__ import annotations

import re

import numpy as np
from faster_whisper import WhisperModel

from app.core.config import get_settings
from app.utils.logger import get_logger
from app.voice.wake_word.base import WakeWordEngine

log = get_logger(__name__)


class WhisperWakeWordEngine(WakeWordEngine):
    """Uses faster-whisper to detect the Friday wake word."""

    def __init__(
        self,
        phrase: str = "friday",
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        self.phrase = phrase.lower().strip()
        self._previous = np.empty(0, dtype=np.int16)
        self.detected_command = False
        self._silence = float(get_settings().get("voice.wake_silence_threshold", 0.004))
        self._pattern = re.compile(r"(?<!\w)" + re.escape(self.phrase) + r"(?!\w)")

        log.info(
            "Loading wake word engine: {} (model={})",
            self.phrase,
            model_size,
        )

        self.model = WhisperModel(
            model_size,
            device=device,
            compute_type=compute_type,
        )

        log.info("Wake word engine loaded.")

    @property
    def sample_rate(self) -> int:
        return 16000

    @property
    def frame_length(self) -> int:
        return 8000

    def reset(self) -> None:
        self._previous = np.empty(0, dtype=np.int16)
        self.detected_command = False

    def process(self, pcm_frame: np.ndarray) -> bool:
        self.detected_command = False
        if pcm_frame.size == 0:
            return False

        frame = pcm_frame.astype(np.float32) / 32768.0
        if float(np.sqrt(np.mean(frame * frame))) < self._silence:
            self._previous = np.empty(0, dtype=np.int16)
            return False
        samples = np.concatenate((self._previous, pcm_frame))
        self._previous = pcm_frame.copy()
        audio = samples.astype(np.float32) / 32768.0

        try:
            segments, _ = self.model.transcribe(
                audio,
                language="en",
                beam_size=1,
                vad_filter=True,
                condition_on_previous_text=False,
            )

            text = " ".join(
                segment.text.strip()
                for segment in segments
            ).lower()

            if not text:
                return False

            match = self._pattern.search(text)
            if match:
                self.detected_command = bool(text[match.end():].strip(" ,.!?:;-"))
                self._previous = np.empty(0, dtype=np.int16)
            return match is not None

        except Exception as exc:
            log.warning("Wake word detection failed: {}", type(exc).__name__)
            return False

    def close(self) -> None:
        self.model = None
        log.info("Wake word engine closed.")
