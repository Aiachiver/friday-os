from __future__ import annotations

import re
import threading
import time
from collections import deque
from enum import Enum, auto
from typing import Protocol

import numpy as np

from app.core.config import get_settings
from app.core.event_bus import Event, EventBus, EventType
from app.utils.logger import get_logger
from app.voice.audio_io import AudioStream, rms_energy
from app.voice.meter import microphone_envelope
from app.voice.stt.base import STTEngine
from app.voice.utterance_gate import UtteranceGate
from app.voice.wake_word.base import WakeWordEngine

log = get_logger(__name__)


class ConversationManagerProtocol(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def pause_listening(self) -> None: ...
    def resume_listening(self) -> None: ...
    def request_listen(self) -> None: ...
    def request_finish(self) -> None: ...


class _State(Enum):
    LISTENING_FOR_WAKE_WORD = auto()
    RECORDING_UTTERANCE = auto()


class NullConversationManager:
    """No-op voice manager used when voice input is unavailable."""

    def start(self) -> None:
        log.warning("Voice input disabled. Running in text-only mode.")

    def stop(self) -> None:
        pass

    def pause_listening(self) -> None:
        pass

    def resume_listening(self) -> None:
        pass

    def request_listen(self) -> None:
        pass

    def request_finish(self) -> None:
        pass


class ConversationManager:
    def __init__(
        self,
        wake_word_engine: WakeWordEngine,
        stt_engine: STTEngine,
        bus: EventBus,
        input_device: int | None = None,
    ) -> None:
        self._wake_word = wake_word_engine
        self._stt = stt_engine
        self._bus = bus
        self._input_device = input_device

        settings = get_settings()
        self._speech_threshold = min(0.02, max(0.002, float(settings.get("voice.speech_start_threshold", 0.004))))
        self._start_timeout = max(5.0, min(20.0, float(settings.get("voice.speech_start_timeout_seconds", 8.0))))
        self._silence_duration_s = max(1.8, min(4.0, float(settings.get("voice.silence_duration_seconds", 1.8))))
        self._max_utterance_s = max(self._start_timeout + 8, min(60.0, float(settings.get("voice.max_utterance_seconds", 30))))

        self._thread: threading.Thread | None = None
        self._stop_flag = threading.Event()
        self._paused = threading.Event()
        self._processing = threading.Event()
        self._manual_listen = threading.Event()
        self._manual_finish = threading.Event()
        self._bus.subscribe(EventType.THINKING_STARTED, lambda event: self._processing.set())
        self._bus.subscribe(EventType.THINKING_FINISHED, lambda event: self._processing.clear())

    # ------------------------------------------------------------------
    # Public lifecycle
    

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            log.warning("ConversationManager is already running.")
            return

        self._stop_flag.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="friday-audio-loop",
            daemon=True,
        )
        self._thread.start()
        log.info("ConversationManager started.")

    def stop(self) -> None:
        self._stop_flag.set()

        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=3.0)

        self._thread = None

        try:
            self._wake_word.close()
        except Exception:
            log.exception("Failed to close wake-word engine.")

        log.info("ConversationManager stopped.")

    def pause_listening(self) -> None:
        self._paused.set()

    def resume_listening(self) -> None:
        self._paused.clear()

    
    def request_listen(self) -> None:
        if self._thread and self._thread.is_alive() and not self._paused.is_set() and not self._processing.is_set():
            self._manual_listen.set()

    def request_finish(self) -> None:
        self._manual_finish.set()

    # Audio loop

    def _run(self) -> None:
        sample_rate = self._wake_word.sample_rate
        frame_length = self._wake_word.frame_length
        frame_duration_s = frame_length / sample_rate

        state = _State.LISTENING_FOR_WAKE_WORD
        utterance_buffer: list[np.ndarray] = []
        wake_frames: deque[np.ndarray] = deque(maxlen=max(1, round(1.2 / frame_duration_s)))
        ambient_levels: deque[float] = deque(maxlen=max(5, round(8.0 / frame_duration_s)))
        gate: UtteranceGate | None = None
        wake_triggered = False
        wake_pre_roll_count = 0
        was_paused = False

        log.info("Audio loop running. sample_rate={}, frame_length={}", sample_rate, frame_length)

        try:
            with AudioStream(sample_rate, frame_length, device=self._input_device) as stream:
                for frame in stream.frames():
                    if self._stop_flag.is_set():
                        break

                    if self._paused.is_set() or self._processing.is_set():
                        was_paused = True
                        self._manual_listen.clear()
                        self._manual_finish.clear()
                        wake_frames.clear()
                        if state is _State.RECORDING_UTTERANCE:
                            state = _State.LISTENING_FOR_WAKE_WORD
                            utterance_buffer.clear()
                            gate = None
                            self._publish(EventType.LISTENING_STOPPED)
                            self._publish(EventType.TRANSCRIPT_EMPTY, {"reason": "interrupted"})
                        continue

                    if was_paused:
                        was_paused = False
                        wake_frames.clear()
                        reset = getattr(self._wake_word, "reset", None)
                        if callable(reset):
                            reset()
                        # Drop audio captured while the assistant was speaking.
                        stream.discard_pending()
                        if not self._manual_listen.is_set():
                            continue

                    energy = rms_energy(frame)
                    if state is _State.LISTENING_FOR_WAKE_WORD:
                        wake_frames.append(frame.copy())
                        manual = self._manual_listen.is_set()
                        detected = False if manual else self._wake_word.process(frame)
                        if not detected and not manual:
                            if not self._manual_listen.is_set():
                                ambient_levels.append(energy)
                                continue
                            manual = True

                        if self._paused.is_set() or self._processing.is_set():
                            continue
                        self._manual_listen.clear()
                        self._manual_finish.clear()
                        state = _State.RECORDING_UTTERANCE
                        wake_triggered = detected and not manual
                        # A low-percentile estimate avoids treating a loud word
                        # or a short transient sound as the room noise floor.
                        ambient = sorted(ambient_levels)
                        noise_floor = ambient[len(ambient) // 5] if ambient else 0.001
                        gate = UtteranceGate(
                            start_timeout=self._start_timeout,
                            end_silence=self._silence_duration_s,
                            max_duration=self._max_utterance_s,
                            noise_floor=noise_floor,
                            sensitivity=self._speech_threshold,
                            speech_seen=wake_triggered and bool(
                                getattr(self._wake_word, "detected_command", False)
                            ),
                        )
                        # Keep the same-utterance command after "Friday", but
                        # never include audio from before a manual mic click.
                        utterance_buffer = list(wake_frames) if wake_triggered else []
                        wake_pre_roll_count = len(utterance_buffer)
                        wake_frames.clear()
                        if wake_triggered:
                            self._publish(EventType.WAKE_WORD_DETECTED)
                        self._publish(EventType.LISTENING_STARTED, {"start_timeout": self._start_timeout})
                        continue

                    if gate is None:
                        state = _State.LISTENING_FOR_WAKE_WORD
                        continue
                    utterance_buffer.append(frame)
                    self._publish(EventType.AUDIO_LEVEL, {
                        "level": min(1.0, energy * 8),
                        "envelope": microphone_envelope(frame),
                    })
                    reason = "complete" if self._manual_finish.is_set() else gate.feed(energy, frame_duration_s)
                    if reason is None:
                        continue

                    self._manual_finish.clear()
                    # Wake-word pre-roll may contain a short command that
                    # ended before the next audio frame. Transcribe that once.
                    audio = utterance_buffer
                    if reason == "no_speech" and wake_triggered:
                        audio = utterance_buffer[:wake_pre_roll_count]
                    self._finish_utterance(
                        audio, sample_rate,
                        wake_triggered=wake_triggered,
                        no_speech=reason == "no_speech",
                    )
                    stream.discard_pending()
                    state = _State.LISTENING_FOR_WAKE_WORD
                    utterance_buffer.clear()
                    wake_frames.clear()
                    gate = None

        except Exception:
            log.exception("Audio loop crashed.")
            self._publish(EventType.VOICE_ENGINE_ERROR)

        finally:
            log.info("Audio loop exited.")


    # Utterance processing

    def _finish_utterance(
        self,
        buffer: list[np.ndarray],
        sample_rate: int,
        *,
        wake_triggered: bool = False,
        no_speech: bool = False,
    ) -> None:
        self._publish(EventType.LISTENING_STOPPED)

        if no_speech and not wake_triggered:
            self._publish(EventType.TRANSCRIPT_EMPTY, {"reason": "no_speech"})
            return
        if not buffer:
            self._publish(EventType.TRANSCRIPT_EMPTY)
            return

        pcm = np.concatenate(buffer)
        # Ignore extremely short commands.
        if pcm.size < sample_rate * 0.3:
            log.debug(
                "Utterance too short ({} samples); skipping.",
                pcm.size,
            )
            self._publish(EventType.TRANSCRIPT_EMPTY)
            return

        try:
            result = self._stt.transcribe(pcm, sample_rate)
        except Exception as exc:
            log.exception("STT transcription failed.")
            self._publish(
                EventType.TRANSCRIPT_FAILED,
                payload={"error": str(exc)},
            )
            return

        text = result.text.strip()
        if wake_triggered:
            text = re.sub(
                r"^(?:(?:hey|okay|ok)\s+)?(?:friday|फ्राइडे|फ्राईडे|फ्राइडेय)(?=$|[\s,!.:?-])[\s,!.:?-]*",
                "", text, flags=re.IGNORECASE,
            ).strip()
        if not text:
            log.debug("Empty transcript; nothing to publish.")
            self._publish(EventType.TRANSCRIPT_EMPTY, {"reason": "no_speech"})
            return

        self._publish(
            EventType.TRANSCRIPT_READY,
            payload={
                "text": text,
                "language": result.language,
                "confidence": result.confidence,
                "timestamp": time.time(),
            },
        )

    # Event helper

    def _publish(
        self,
        event_type: EventType,
        payload: dict[str, object] | None = None,
    ) -> None:
        self._bus.publish_sync(
            Event(
                event_type,
                payload=payload or {},
            )
        )
