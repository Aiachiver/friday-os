"""Display state derived from voice and command events, not animation timers."""

from dataclasses import dataclass


@dataclass
class VoiceState:
    available: bool
    listening: bool = False
    transcribing: bool = False
    thinking: bool = False
    speaking: bool = False

    @property
    def phase(self) -> str:
        if self.speaking:
            return "speaking"
        if self.thinking:
            return "thinking"
        if self.transcribing:
            return "transcribing"
        if self.listening and self.available:
            return "listening"
        return "idle" if self.available else "disabled"

    def apply(self, event: str) -> None:
        if event == "LISTENING_STARTED":
            self.listening = True
            self.transcribing = False
        elif event == "LISTENING_STOPPED":
            self.listening = False
            self.transcribing = True
        elif event in {"TRANSCRIPT_EMPTY", "TRANSCRIPT_FAILED"}:
            self.transcribing = False
        elif event == "TRANSCRIPT_READY":
            self.transcribing = False
        elif event == "THINKING_STARTED":
            self.thinking = True
            self.transcribing = False
        elif event == "THINKING_FINISHED":
            self.thinking = False
            self.transcribing = False
        elif event == "SPEAKING_STARTED":
            self.speaking = True
        elif event == "SPEAKING_FINISHED":
            self.speaking = False
        elif event == "VOICE_ENGINE_ERROR":
            self.available = False
            self.listening = self.transcribing = False
