from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPaintEvent, QPainter, QResizeEvent, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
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
from app.gui.chat_delegate import ChatMessageDelegate
from app.gui.plugins_dialog import PluginsDialog
from app.gui.settings_dialog import SettingsDialog
from app.gui.voice_orb import COLORS, VoiceOrb
from app.gui.voice_state import VoiceState
from app.plugins.registry import PluginManager
from app.voice.tts.piper_engine import neural_voice_available

_STATUS_LABELS = {
    "idle": ("Ready to listen", 'Say "Friday" or click the microphone.'),
    "listening": ("Listening", "Take your time. I will listen until you finish speaking."),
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
        self._state_labels = QVBoxLayout()
        self._state_labels.setSpacing(4)
        self._state_labels.addWidget(self._title)
        self._state_labels.addWidget(self._subtitle)
        self._controls_layout = QVBoxLayout()
        self._controls_layout.setSpacing(7)
        self._state_row = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self._state_row.setSpacing(12)
        self._state_row.addLayout(self._state_labels, 1)
        self._state_row.addLayout(self._controls_layout, 1)
        self._layout.addLayout(self._state_row)
        self.set_status("idle")

    def set_status(self, status_key: str, subtitle: str | None = None) -> None:
        title, description = _STATUS_LABELS[status_key]
        self._orb.set_phase(status_key)
        self._title.setText(title)
        self._title.setStyleSheet(f"color: {COLORS[status_key]};")
        self._subtitle.setText(subtitle or description)

    def set_level(self, level: float, envelope: Iterable[float] = ()) -> None:
        self._orb.set_level(level, envelope)

    def set_cinematic(self, enabled: bool) -> None:
        self._orb.set_cinematic(enabled)
        self._title.setObjectName("ImmersiveStateTitle" if enabled else "StateTitle")
        self._title.style().unpolish(self._title)
        self._title.style().polish(self._title)
        self._layout.setContentsMargins(22, 16, 22, 18)
        self._layout.setSpacing(9 if enabled else 12)
        self._state_row.setDirection(
            QBoxLayout.Direction.LeftToRight if enabled else QBoxLayout.Direction.TopToBottom
        )
        self.setObjectName("ImmersivePanel" if enabled else "StatusCard")
        self.style().unpolish(self)
        self.style().polish(self)


class ActivityLog(QListWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setSpacing(5)
        self.setUniformItemSizes(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("Conversation")
        self.setItemDelegate(ChatMessageDelegate(self))
        self._copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self)
        self._copy_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._copy_shortcut.activated.connect(self._copy_selected)

    def _copy_selected(self) -> None:
        text = "\n\n".join(item.text() for item in self.selectedItems())
        if text:
            QApplication.clipboard().setText(text)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.doItemsLayout()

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
        item.setData(Qt.ItemDataRole.UserRole, kind)
        self.addItem(item)
        if self.count() > 200:
            self.takeItem(0)
        self.scrollToBottom()


class PreviewCaption(QLabel):
    """A single-line preview; the full reply remains in the conversation."""

    def __init__(self) -> None:
        super().__init__("")
        self._full_text = ""
        self.setWordWrap(False)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(28)
        self.setMaximumWidth(800)

    def set_preview(self, text: str) -> None:
        self._full_text = text
        self.setToolTip("")  # Do not expose private content in floating tooltips.
        self._fit_text()

    def _fit_text(self) -> None:
        self.setText(self.fontMetrics().elidedText(
            self._full_text, Qt.TextElideMode.ElideRight, max(1, self.width() - 22)
        ))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_text()

    def has_text(self) -> bool:
        return bool(self._full_text)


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
    voice_cloud_mode_changed = Signal(bool)

    def __init__(self, bus: EventBus, voice_enabled: bool, plugin_manager: PluginManager) -> None:
        super().__init__()
        self._bus = bus
        self._plugin_manager = plugin_manager
        self._voice_state = VoiceState(voice_enabled)
        self._busy = False
        self._cloud_notice_accepted = False
        self._voice_cloud_session = False
        self._immersive = False
        self._restore_maximized = False
        self.setWindowTitle(f"FRIDAY OS v{__version__}")
        icon_path = Path(__file__).resolve().parent / "assets" / "icons" / "app_icon.png"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setMinimumSize(760, 530)
        self.resize(1180, 760)
        self._build_ui()
        self._wire_events()
        self._fullscreen_shortcut = QShortcut(QKeySequence("F11"), self)
        self._fullscreen_shortcut.activated.connect(self._toggle_immersive)
        self._exit_shortcut = QShortcut(QKeySequence("Esc"), self)
        self._exit_shortcut.setEnabled(False)
        self._exit_shortcut.activated.connect(self._leave_immersive)
        self._focus_chat_shortcut = QShortcut(QKeySequence("Ctrl+L"), self)
        self._focus_chat_shortcut.activated.connect(self._focus_conversation)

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
        self._voice_mode = QPushButton("Voice: private")
        self._voice_mode.setObjectName("PrivacyBadge")
        self._voice_mode.setToolTip("Enable or disable cloud AI voice conversation for this session.")
        self._voice_mode.clicked.connect(self._toggle_voice_cloud)
        header.addWidget(self._voice_mode)
        settings = QPushButton("Settings")
        settings.clicked.connect(self._open_settings_dialog)
        header.addWidget(settings)
        plugins = QPushButton("Plugins")
        plugins.clicked.connect(self._open_plugins_dialog)
        header.addWidget(plugins)
        self._chat_toggle = QPushButton("Show conversation")
        self._chat_toggle.clicked.connect(self._toggle_conversation)
        self._chat_toggle.hide()
        header.addWidget(self._chat_toggle)
        self._fullscreen_button = QPushButton("Fullscreen  F11")
        self._fullscreen_button.setObjectName("ModeButton")
        self._fullscreen_button.setToolTip("Enter cinematic fullscreen mode (F11)")
        self._fullscreen_button.clicked.connect(self._toggle_immersive)
        header.addWidget(self._fullscreen_button)
        layout.addLayout(header)

        body = QHBoxLayout()
        self._body = body
        body.setSpacing(18)
        self.status_card = StatusCard()
        self.status_card.setMinimumWidth(235)
        self.status_card.setMaximumWidth(460)

        self._mic_button = QPushButton("Start listening")
        self._mic_button.setObjectName("Primary")
        self._mic_button.setMinimumHeight(42)
        self._mic_button.clicked.connect(self._on_mic)
        controls = QHBoxLayout()
        controls.setSpacing(10)
        controls.addStretch()
        controls.addWidget(self._mic_button)
        self._preview_button = QPushButton("Test voice")
        self._preview_button.clicked.connect(lambda checked=False: self.voice_preview_requested.emit())
        self._preview_button.setMinimumHeight(42)
        controls.addWidget(self._preview_button)
        controls.addStretch()
        self._reply_preview = PreviewCaption()
        self._reply_preview.setObjectName("ReplyPreview")
        self._reply_preview.hide()
        preview_row = QHBoxLayout()
        preview_row.addStretch(1)
        preview_row.addWidget(self._reply_preview, stretch=8)
        preview_row.addStretch(1)
        self.status_card._layout.insertLayout(1, preview_row)
        self.status_card._controls_layout.addLayout(controls)
        settings = get_settings()
        neural = (
            settings.get("voice.tts_engine", "edge_tts") != "pyttsx3"
            and neural_voice_available(settings.user_data_root / "voices")
        )
        voice_label = QLabel("Local neural voice" if neural else "Windows local voice")
        voice_label.setObjectName("Muted")
        voice_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_card._controls_layout.addWidget(voice_label)
        self._mic_note = mic_note = QLabel("Private speech stays local. Cloud AI is optional.")
        mic_note.setObjectName("Muted")
        mic_note.setWordWrap(True)
        mic_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_card._controls_layout.addWidget(mic_note)
        body.addWidget(self.status_card, stretch=4)

        chat = QFrame()
        self._chat_panel = chat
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
        body.addWidget(chat, stretch=5)
        layout.addLayout(body, stretch=1)

        self._footer = footer = QLabel("Session-only chat  ·  Photos stay local unless you approve cloud vision.")
        footer.setObjectName("Muted")
        footer.setWordWrap(True)
        layout.addWidget(footer)
        self.setCentralWidget(central)
        self.setStyleSheet(_DARK_STYLESHEET)
        self._refresh_state()

    def _toggle_immersive(self) -> None:
        if self._immersive:
            self._leave_immersive()
            return
        self._restore_maximized = self.isMaximized()
        self._set_immersive_layout(True)
        self.showFullScreen()

    def _leave_immersive(self) -> None:
        if not self._immersive:
            return
        self._set_immersive_layout(False)
        if self._restore_maximized:
            self.showMaximized()
        else:
            self.showNormal()

    def _set_immersive_layout(self, enabled: bool) -> None:
        self._immersive = enabled
        self.status_card.set_cinematic(enabled)
        self.status_card.setMaximumWidth(16777215 if enabled else 460)
        self._chat_panel.setMaximumWidth(490 if enabled else 16777215)
        self._body.setStretch(0, 4)
        self._body.setStretch(1, 1 if enabled else 5)
        self._chat_toggle.setVisible(enabled)
        self._mic_note.setVisible(not enabled)
        self._exit_shortcut.setEnabled(enabled)
        self._fullscreen_button.setText("Exit fullscreen  Esc" if enabled else "Fullscreen  F11")
        self._fullscreen_button.setToolTip(
            "Return to the dashboard (Esc or F11)" if enabled else "Enter cinematic fullscreen mode (F11)"
        )
        self._footer.setText(
            "F11 / Esc: exit fullscreen  ·  Ctrl+L: open conversation  ·  Private by default"
            if enabled else "Session-only chat  ·  Photos stay local unless you approve cloud vision."
        )
        # In text-only mode, or when a draft exists, keep the composer available.
        self._set_conversation_visible(not enabled or not self._voice_state.available or bool(self.text_input.text()))

    def _set_conversation_visible(self, visible: bool) -> None:
        self._chat_panel.setVisible(visible)
        self._chat_toggle.setText("Hide conversation" if visible else "Show conversation")
        self._refresh_preview()

    def _toggle_conversation(self) -> None:
        if self._immersive:
            self._set_conversation_visible(self._chat_panel.isHidden())

    def _focus_conversation(self) -> None:
        self._set_conversation_visible(True)
        self.text_input.setFocus()

    def _set_preview(self, text: str, speaker: str = "FRIDAY") -> None:
        line = " ".join(str(text).split())
        if len(line) > 280:
            line = line[:277].rstrip() + "…"
        self._reply_preview.set_preview(f"{speaker}  ·  {line}" if line else "")
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        self._reply_preview.setVisible(
            self._immersive and self._chat_panel.isHidden() and self._reply_preview.has_text()
        )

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
        self._voice_mode.setEnabled(not self._busy and self._voice_state.available)
        if self._immersive and not self._voice_state.available and self._chat_panel.isHidden():
            self._set_conversation_visible(True)

    def _open_plugins_dialog(self) -> None:
        dialog = PluginsDialog(self._plugin_manager, parent=self)
        dialog.exec()

    def _open_settings_dialog(self) -> None:
        dialog = SettingsDialog(parent=self)
        dialog.exec()
        self.status_card._orb.set_animated(bool(get_settings().get("gui.animations_enabled", True)))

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

    def _set_voice_cloud(self, enabled: bool) -> None:
        self._voice_cloud_session = enabled
        self._voice_mode.setText("AI voice chat ON" if enabled else "Voice: private")
        self._voice_mode.setStyleSheet(
            "background: #302550; color: #e9ccff; border: 1px solid #7955a5;"
            "border-radius: 14px; padding: 6px 12px;" if enabled else ""
        )
        self._mic_note.setText(
            "General voice requests can go to cloud AI. Say 'private' first to keep a request local."
            if enabled else "Private speech stays local. Cloud AI is optional."
        )
        self.voice_cloud_mode_changed.emit(enabled)

    def _toggle_voice_cloud(self) -> None:
        if self._voice_cloud_session:
            self._set_voice_cloud(False)
            return
        answer = QMessageBox.question(
            self, "Enable AI voice chat?",
            "Local commands run on this PC; explicitly requested web searches open the website with your query. "
            "Other spoken requests will send their text to configured "
            "AI providers, which may retain it. Approved AI chat context may be reused. Saved notes, private "
            "chat, local file results and photos are not automatically included. Say 'private' before a request "
            "to keep it local. Do not speak passwords. This setting resets when you clear chat or restart.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._set_voice_cloud(True)

    def _on_clear_chat(self) -> None:
        if self._busy:
            return
        self.activity_log.clear()
        self._reply_preview.set_preview("")
        self._refresh_preview()
        self.text_input.clear()
        self._share_knowledge.setChecked(False)
        self._cloud_notice_accepted = False
        self._set_voice_cloud(False)
        self.chat_cleared.emit()

    async def _on_response_ready(self, event: Event) -> None:
        text = str(event.payload.get("text", ""))
        self.activity_log.add_entry(f"FRIDAY: {text}", kind="friday")
        self._set_preview(text)

    async def _on_state_event(self, event: Event) -> None:
        self._voice_state.apply(event.type.name)
        self._refresh_state()

    async def _on_audio_level(self, event: Event) -> None:
        if self._voice_state.phase == "listening":
            envelope = event.payload.get("envelope", ())
            self.status_card.set_level(float(event.payload.get("level", 0)), envelope)

    async def _on_transcript_ready(self, event: Event) -> None:
        text = event.payload.get("text", "")
        self.activity_log.add_entry(f"You (voice): {text}", kind="user")
        self._set_preview(text, "You")
        await self._on_state_event(event)

    async def _on_transcript_failed(self, event: Event) -> None:
        self.activity_log.add_entry("Could not understand audio", kind="error")
        self._set_preview("Could not understand audio. Try again.")
        await self._on_state_event(event)

    async def _on_transcript_empty(self, event: Event) -> None:
        await self._on_state_event(event)
        if event.payload.get("reason") == "no_speech":
            self._set_preview("No speech heard. Try again, or check Settings → Voice → Microphone.")

    async def _on_speaking_started(self, event: Event) -> None:
        await self._on_state_event(event)
        text = event.payload.get("text", "")
        if text:
            self.activity_log.add_entry(f"FRIDAY: {text}", kind="friday")
            self._set_preview(text)


_DARK_STYLESHEET = """
QMainWindow, QDialog, #Dashboard {
    background-color: #050b15;
    color: #ecf3ff;
    font-family: "Segoe UI";
    font-size: 13px;
}
QWidget { color: #ecf3ff; font-family: "Segoe UI"; font-size: 13px; }
QLabel { background: transparent; }
#Brand { font-size: 30px; font-weight: 700; color: #dffbff; }
#StateTitle { font-size: 23px; font-weight: 600; }
#ImmersiveStateTitle { font-size: 34px; font-weight: 600; }
#ReplyPreview { color: #cfeaf2; font-size: 14px; padding: 7px 10px; }
#SectionTitle { font-size: 18px; font-weight: 600; }
#Muted { color: #9eacc3; font-size: 12px; }
#PrivacyBadge {
    background: #152e32; color: #a2f0d8;
    border: 1px solid #27534d; border-radius: 14px; padding: 6px 12px;
}
#StatusCard, #ChatPanel {
    background: #091321;
    border: 1px solid #244258;
    border-radius: 16px;
}
#ImmersivePanel {
    background: #070f1d; border: 1px solid #1b3449; border-radius: 16px;
}
QListWidget {
    background: #0b1524; border: 1px solid #27364c;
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
QPushButton#ModeButton { background: #102838; color: #89e5fa; border: 1px solid #2b6074; }
QPushButton#ModeButton:hover { background: #19435b; }
QPushButton#Primary { background: #63def0; color: #082834; border-color: #63def0; }
QPushButton#Primary:hover { background: #a0f4ff; }
QPushButton:disabled, QPushButton#Primary:disabled {
    background: #1b2534; border-color: #29364a; color: #748398;
}
QScrollBar:vertical { background: transparent; width: 9px; margin: 3px; }
QScrollBar::handle:vertical { background: #41536d; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""
