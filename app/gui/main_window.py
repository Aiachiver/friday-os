from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPaintEvent, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app._version import __version__
from app.core.config import get_settings
from app.core.event_bus import Event, EventBus, EventType
from app.gui.plugins_dialog import PluginsDialog
from app.gui.settings_dialog import SettingsDialog
from app.gui.voice_orb import COLORS, VoiceOrb
from app.gui.voice_state import VoiceState
from app.plugins.registry import PluginManager
from app.voice.tts.piper_engine import neural_voice_available

_STATUS_LABELS = {
    "idle": ("Ready to listen", 'Say "Friday" or click the microphone.'),
    "listening": ("Listening", "Speak now. I will listen until you pause."),
    "transcribing": ("Understanding", "Converting your speech to text locally."),
    "thinking": ("Processing", "Working on your request."),
    "speaking": ("Speaking", "Reading the response aloud."),
    "disabled": ("Text mode", "Microphone disabled. You can still type below."),
}


class StatusCard(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("StatusCard")
        self._orb = VoiceOrb(animated=bool(get_settings().get("gui.animations_enabled", True)))
        self._orb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._title = QLabel("Ready to listen")
        self._title.setObjectName("StateTitle")
        self._subtitle = QLabel("")
        self._subtitle.setObjectName("Muted")
        for label in (self._title, self._subtitle):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(18, 18, 18, 18)
        self._layout.setSpacing(12)
        self._layout.addWidget(self._orb, stretch=1)
        self._layout.addWidget(self._title)
        self._layout.addWidget(self._subtitle)
        self.set_status("idle")

    def set_status(self, status_key: str, subtitle: str | None = None) -> None:
        title, description = _STATUS_LABELS[status_key]
        self._orb.set_phase(status_key)
        self._title.setText(title)
        self._title.setStyleSheet(f"color: {COLORS[status_key]};")
        self._subtitle.setText(subtitle or description)

    def set_level(self, level: float) -> None:
        self._orb.set_level(level)


class ActivityLog(QListWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSpacing(5)
        self.setUniformItemSizes(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("Conversation")

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if not self.count():
            painter = QPainter(self.viewport())
            painter.setPen(QColor("#9eacc3"))
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, "Start with voice or type a message")
            painter.end()

    def add_entry(self, text: str, kind: str = "info") -> None:
        timestamp = datetime.now().strftime("%H:%M")
        if kind in {"user", "friday"}:
            who, separator, message = text.partition(": ")
            display = f"{who}  ·  {timestamp}\n{message}" if separator else text
        else:
            display = f"{timestamp}  ·  {text}"
        item = QListWidgetItem(display)
        item.setForeground(QColor({
            "user": "#d8f4ff", "friday": "#e6e5ff", "error": "#ffc5be",
        }.get(kind, "#aebdd2")))
        item.setBackground(QColor({
            "user": "#173346", "friday": "#20263e", "error": "#3f252e",
        }.get(kind, "#192334")))
        self.addItem(item)
        if self.count() > 200:
            self.takeItem(0)
        self.scrollToBottom()


class MainWindow(QMainWindow):
    # Emitted when the user submits text via the input box. The Orchestrator
    # doesn't import Qt at all — main.py bridges this signal to a real
    # COMMAND_SUBMITTED event on the bus, keeping Qt out of core/.
    command_submitted = Signal(str)
    cloud_command_submitted = Signal(str, bool)
    photo_submitted = Signal(str, bool, str)
    chat_cleared = Signal()
    listen_requested = Signal()
    finish_listening_requested = Signal()
    voice_preview_requested = Signal()

    def __init__(self, bus: EventBus, voice_enabled: bool, plugin_manager: PluginManager) -> None:
        super().__init__()
        self._bus = bus
        self._plugin_manager = plugin_manager
        self._voice_state = VoiceState(voice_enabled)
        self._busy = False
        self._cloud_notice_accepted = False
        self.setWindowTitle(f"FRIDAY OS v{__version__}")
        icon_path = Path(__file__).resolve().parent / "assets" / "icons" / "app_icon.png"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setMinimumSize(760, 530)
        self.resize(1060, 720)
        self._build_ui()
        self._wire_events()

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("Dashboard")
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(18)

        header = QHBoxLayout()
        title = QLabel("FRIDAY")
        title.setObjectName("Brand")
        version = QLabel(f"OS  /  {__version__}")
        version.setObjectName("Muted")
        header.addWidget(title)
        header.addWidget(version, alignment=Qt.AlignmentFlag.AlignBottom)
        header.addStretch()
        privacy = QLabel("●  Private by default")
        privacy.setObjectName("PrivacyBadge")
        header.addWidget(privacy)
        settings = QPushButton("Settings")
        settings.clicked.connect(self._open_settings_dialog)
        header.addWidget(settings)
        plugins = QPushButton("Plugins")
        plugins.clicked.connect(self._open_plugins_dialog)
        header.addWidget(plugins)
        layout.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(18)
        self.status_card = StatusCard()
        self.status_card.setMinimumWidth(210)
        self.status_card.setMaximumWidth(290)

        self._mic_button = QPushButton("Start listening")
        self._mic_button.setObjectName("Primary")
        self._mic_button.setMinimumHeight(42)
        self._mic_button.clicked.connect(self._on_mic)
        self.status_card._layout.addWidget(self._mic_button)
        self._preview_button = QPushButton("Test voice")
        self._preview_button.clicked.connect(lambda checked=False: self.voice_preview_requested.emit())
        self.status_card._layout.addWidget(self._preview_button)
        settings = get_settings()
        neural = (
            settings.get("voice.tts_engine", "edge_tts") != "pyttsx3"
            and neural_voice_available(settings.user_data_root / "voices")
        )
        voice_label = QLabel("Local neural voice" if neural else "Windows local voice")
        voice_label.setObjectName("Muted")
        voice_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_card._layout.addWidget(voice_label)
        mic_note = QLabel("Private speech stays local. Cloud AI is optional.")
        mic_note.setObjectName("Muted")
        mic_note.setWordWrap(True)
        mic_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_card._layout.addWidget(mic_note)
        body.addWidget(self.status_card, stretch=1)

        chat = QFrame()
        chat.setObjectName("ChatPanel")
        chat_layout = QVBoxLayout(chat)
        chat_layout.setContentsMargins(16, 16, 16, 16)
        chat_layout.setSpacing(12)

        chat_header = QHBoxLayout()
        log_label = QLabel("Conversation")
        log_label.setObjectName("SectionTitle")
        chat_header.addWidget(log_label)
        chat_header.addStretch()
        self._clear_button = QPushButton("Clear chat")
        self._clear_button.clicked.connect(self._on_clear_chat)
        chat_header.addWidget(self._clear_button)
        chat_layout.addLayout(chat_header)
        self.activity_log = ActivityLog()
        chat_layout.addWidget(self.activity_log, stretch=1)

        self.text_input = QLineEdit()
        self.text_input.setPlaceholderText("Talk to FRIDAY privately…")
        self.text_input.setMinimumHeight(46)
        self.text_input.returnPressed.connect(self._on_submit)
        chat_layout.addWidget(self.text_input)

        input_row = QHBoxLayout()
        self._photo_button = QPushButton("Attach photo")
        self._photo_button.clicked.connect(self._on_photo)
        input_row.addWidget(self._photo_button)
        input_row.addStretch()
        self._cloud_button = QPushButton("Ask AI")
        self._cloud_button.setToolTip("Send this request to a cloud AI provider after permission.")
        self._cloud_button.clicked.connect(self._on_cloud_submit)
        input_row.addWidget(self._cloud_button)
        self._send_button = QPushButton("Send privately")
        self._send_button.setObjectName("Primary")
        self._send_button.clicked.connect(self._on_submit)
        input_row.addWidget(self._send_button)
        chat_layout.addLayout(input_row)

        self._share_knowledge = QCheckBox("Share relevant knowledge with next Ask AI")
        self._share_knowledge.setToolTip("Off by default. This may send selected saved facts or knowledge passages.")
        chat_layout.addWidget(self._share_knowledge)
        body.addWidget(chat, stretch=2)
        layout.addLayout(body, stretch=1)

        footer = QLabel("Session-only chat  ·  Photos stay local unless you approve cloud vision.")
        footer.setObjectName("Muted")
        footer.setWordWrap(True)
        layout.addWidget(footer)
        self.setCentralWidget(central)
        self.setStyleSheet(_DARK_STYLESHEET)
        self._refresh_state()

    def _wire_events(self) -> None:
        self._bus.subscribe(EventType.RESPONSE_READY, self._on_response_ready)
        self._bus.subscribe(EventType.TRANSCRIPT_READY, self._on_transcript_ready)
        self._bus.subscribe(EventType.TRANSCRIPT_FAILED, self._on_transcript_failed)
        self._bus.subscribe(EventType.TRANSCRIPT_EMPTY, self._on_transcript_empty)
        self._bus.subscribe(EventType.SPEAKING_STARTED, self._on_speaking_started)
        self._bus.subscribe(EventType.AUDIO_LEVEL, self._on_audio_level)
        for event_type in (
            EventType.THINKING_STARTED, EventType.THINKING_FINISHED,
            EventType.LISTENING_STARTED, EventType.LISTENING_STOPPED,
            EventType.SPEAKING_FINISHED, EventType.VOICE_ENGINE_ERROR,
        ):
            self._bus.subscribe(event_type, self._on_state_event)

    def _on_mic(self) -> None:
        if self._voice_state.phase == "listening":
            self.finish_listening_requested.emit()
        elif self._voice_state.phase == "idle":
            self.listen_requested.emit()

    def _refresh_state(self) -> None:
        phase = self._voice_state.phase
        self.status_card.set_status(phase)
        self._busy = phase not in {"idle", "disabled"}
        for button in (self._send_button, self._cloud_button, self._photo_button,
                       self._clear_button, self._preview_button):
            button.setEnabled(not self._busy)
        self._mic_button.setEnabled(phase in {"idle", "listening"})
        self._mic_button.setText("Finish listening" if phase == "listening" else "Start listening")
        self._share_knowledge.setEnabled(not self._busy)

    def _open_plugins_dialog(self) -> None:
        dialog = PluginsDialog(self._plugin_manager, parent=self)
        dialog.exec()

    def _open_settings_dialog(self) -> None:
        dialog = SettingsDialog(parent=self)
        dialog.exec()

    def _on_submit(self) -> None:
        text = self.text_input.text().strip()
        if not text or self._busy:
            return
        self.text_input.clear()
        self._share_knowledge.setChecked(False)
        self.activity_log.add_entry(f"You (private): {text}", kind="user")
        self.command_submitted.emit(text)

    def _on_cloud_submit(self) -> None:
        text = self.text_input.text().strip()
        if not text or self._busy:
            return
        share = self._share_knowledge.isChecked()
        if not self._cloud_notice_accepted or share:
            disclosure = (
                "Ask AI sends your message and, if enabled, earlier Ask AI messages "
                "from this session to configured external AI providers. "
                "They may retain or process that data. Private chat, local tool results "
                "and photos are not automatically shared."
            )
            if share:
                disclosure += "\n\nYou also chose to share relevant saved facts and knowledge passages for this turn."
            disclosure += "\n\nDon't send passwords, credentials or sensitive content. Continue?"
            answer = QMessageBox.question(
                self, "Cloud AI permission", disclosure,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self._cloud_notice_accepted = True
        self.text_input.clear()
        self._share_knowledge.setChecked(False)
        self.activity_log.add_entry(f"You (cloud AI): {text}", kind="user")
        self.cloud_command_submitted.emit(text, share)

    def _on_photo(self) -> None:
        if self._busy:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a photo", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)"
        )
        if not path:
            return
        choice = QMessageBox(self)
        choice.setWindowTitle("Photo privacy")
        choice.setText("Read this photo locally or explicitly send it for cloud vision?")
        choice.setInformativeText(
            "Local inspection reads text with Tesseract and image dimensions. "
            "Cloud vision sends the image pixels to one configured vision provider, "
            "which may retain or process them. Metadata is removed before sending."
        )
        local_button = choice.addButton("Read locally", QMessageBox.ButtonRole.AcceptRole)
        cloud_button = choice.addButton("Send to cloud vision", QMessageBox.ButtonRole.ActionRole)
        choice.addButton(QMessageBox.StandardButton.Cancel)
        choice.setDefaultButton(local_button)
        choice.exec()
        clicked = choice.clickedButton()
        if clicked not in (local_button, cloud_button):
            return
        cloud = clicked == cloud_button
        question = ""
        if cloud:
            question, ok = QInputDialog.getText(
                self, "Cloud vision question", "What should the AI look for? (optional)"
            )
            if not ok:
                return
        self.activity_log.add_entry("Photo selected: " + ("cloud vision approved" if cloud else "local inspection"))
        self.photo_submitted.emit(path, cloud, question)

    def _on_clear_chat(self) -> None:
        if self._busy:
            return
        self.activity_log.clear()
        self.text_input.clear()
        self._share_knowledge.setChecked(False)
        self._cloud_notice_accepted = False
        self.chat_cleared.emit()

    async def _on_response_ready(self, event: Event) -> None:
        self.activity_log.add_entry(f"FRIDAY: {event.payload.get('text', '')}", kind="friday")

    async def _on_state_event(self, event: Event) -> None:
        self._voice_state.apply(event.type.name)
        self._refresh_state()

    async def _on_audio_level(self, event: Event) -> None:
        if self._voice_state.phase == "listening":
            self.status_card.set_level(float(event.payload.get("level", 0)))

    async def _on_transcript_ready(self, event: Event) -> None:
        text = event.payload.get("text", "")
        self.activity_log.add_entry(f"You (voice): {text}", kind="user")
        await self._on_state_event(event)

    async def _on_transcript_failed(self, event: Event) -> None:
        self.activity_log.add_entry("Could not understand audio", kind="error")
        await self._on_state_event(event)

    async def _on_transcript_empty(self, event: Event) -> None:
        await self._on_state_event(event)

    async def _on_speaking_started(self, event: Event) -> None:
        await self._on_state_event(event)
        text = event.payload.get("text", "")
        if text:
            self.activity_log.add_entry(f"FRIDAY: {text}", kind="friday")


_DARK_STYLESHEET = """
QMainWindow, QDialog, #Dashboard {
    background-color: #0d1421;
    color: #ecf3ff;
    font-family: "Segoe UI";
    font-size: 13px;
}
QWidget { color: #ecf3ff; font-family: "Segoe UI"; font-size: 13px; }
QLabel { background: transparent; }
#Brand { font-size: 32px; font-weight: 700; }
#StateTitle { font-size: 23px; font-weight: 600; }
#SectionTitle { font-size: 18px; font-weight: 600; }
#Muted { color: #9eacc3; font-size: 12px; }
#PrivacyBadge {
    background: #152e32; color: #a2f0d8;
    border: 1px solid #27534d; border-radius: 14px; padding: 6px 12px;
}
#StatusCard, #ChatPanel {
    background: #141e2e;
    border: 1px solid #27364c;
    border-radius: 16px;
}
QListWidget {
    background: #101827; border: 1px solid #27364c;
    border-radius: 12px; padding: 8px; outline: none;
}
QListWidget::item {
    padding: 12px; border: 1px solid transparent; border-radius: 8px;
}
QListWidget::item:selected { border: 1px solid #6198b7; color: #ffffff; }
QLineEdit, QComboBox {
    background: #0f1928; border: 1px solid #34465e;
    border-radius: 10px; padding: 10px 12px; color: #edf4ff;
    selection-background-color: #365d80;
}
QLineEdit:focus { border: 1px solid #6bd9d7; }
QPushButton {
    background: #202e42; color: #dbe7f9; border: 1px solid #35465d;
    border-radius: 9px; padding: 9px 13px; font-weight: 600;
}
QPushButton:hover { background: #30435d; }
QPushButton:pressed { background: #142233; }
QPushButton#Primary { background: #79e0d4; color: #0e292d; border-color: #79e0d4; }
QPushButton#Primary:hover { background: #a0f2e4; }
QPushButton:disabled, QPushButton#Primary:disabled {
    background: #1b2534; border-color: #29364a; color: #748398;
}
QScrollBar:vertical { background: transparent; width: 9px; margin: 3px; }
QScrollBar::handle:vertical { background: #41536d; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""
