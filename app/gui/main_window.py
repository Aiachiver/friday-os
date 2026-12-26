"""
Main dashboard window.

A status card that reflects real voice-pipeline state (idle / listening
/ speaking / voice-disabled), a scrolling activity log fed by real
events off the bus, a text input that lets you talk to FRIDAY without a
working microphone, and (Phase 6) a Plugins button opening a dialog to
enable/disable discovered plugins.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app._version import __version__
from app.core.event_bus import Event, EventBus, EventType
from app.gui.plugins_dialog import PluginsDialog
from app.gui.settings_dialog import SettingsDialog
from app.plugins.registry import PluginManager
from app.utils.logger import get_logger

log = get_logger(__name__)

_STATUS_COLORS = {
    "idle": "#5A6472",
    "listening": "#00D4FF",
    "speaking": "#00E08A",
    "disabled": "#E0A400",
    "error": "#E04A4A",
}


class StatusCard(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("StatusCard")
        self.setFixedHeight(96)

        self._dot = QLabel("●")
        self._dot.setStyleSheet(f"color: {_STATUS_COLORS['idle']}; font-size: 28px;")

        self._title = QLabel("FRIDAY")
        title_font = QFont()
        title_font.setPointSize(18)
        title_font.setBold(True)
        self._title.setFont(title_font)

        self._subtitle = QLabel("Initializing...")
        self._subtitle.setStyleSheet("color: #9AA4B2;")

        text_layout = QVBoxLayout()
        text_layout.addWidget(self._title)
        text_layout.addWidget(self._subtitle)
        text_layout.setSpacing(2)

        layout = QHBoxLayout(self)
        layout.addWidget(self._dot)
        layout.addLayout(text_layout)
        layout.addStretch()

    def set_status(self, status_key: str, subtitle: str) -> None:
        color = _STATUS_COLORS.get(status_key, _STATUS_COLORS["idle"])
        self._dot.setStyleSheet(f"color: {color}; font-size: 28px;")
        self._subtitle.setText(subtitle)


class ActivityLog(QListWidget):
    def add_entry(self, text: str, kind: str = "info") -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        item = QListWidgetItem(f"[{timestamp}]  {text}")
        if kind == "user":
            item.setForeground(QColor("#00D4FF"))
        elif kind == "friday":
            item.setForeground(QColor("#00E08A"))
        elif kind == "error":
            item.setForeground(QColor("#E04A4A"))
        else:
            item.setForeground(QColor("#9AA4B2"))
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

    def __init__(self, bus: EventBus, voice_enabled: bool, plugin_manager: PluginManager) -> None:
        super().__init__()
        self._bus = bus
        self._plugin_manager = plugin_manager
        self._voice_enabled = voice_enabled
        self._busy = False
        self._cloud_notice_accepted = False
        self.setWindowTitle(f"FRIDAY OS v{__version__}")
        icon_path = Path(__file__).resolve().parent / "assets" / "icons" / "app_icon.png"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(800, 600)
        self._build_ui(voice_enabled)
        self._wire_events()

    def _build_ui(self, voice_enabled: bool) -> None:
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        self.status_card = StatusCard()

        top_row = QHBoxLayout()
        top_row.addWidget(self.status_card, stretch=1)
        settings_button = QPushButton("Settings")
        settings_button.clicked.connect(self._open_settings_dialog)
        top_row.addWidget(settings_button, alignment=Qt.AlignmentFlag.AlignTop)
        plugins_button = QPushButton("Plugins")
        plugins_button.clicked.connect(self._open_plugins_dialog)
        top_row.addWidget(plugins_button, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top_row)

        if voice_enabled:
            self.status_card.set_status("idle", 'Listening for wake word: "Friday"')
        else:
            self.status_card.set_status(
                "disabled",
                "Voice input disabled — wake word not configured. Text mode only.",
            )

        privacy_label = QLabel("Private by default · local voice · chat stays in this session")
        privacy_label.setStyleSheet("color: #68DCC4; font-size: 12px;")
        privacy_label.setWordWrap(True)
        layout.addWidget(privacy_label)

        log_label = QLabel("Conversation")
        log_label.setStyleSheet("color: #9AA4B2; font-weight: bold;")
        layout.addWidget(log_label)

        self.activity_log = ActivityLog()
        layout.addWidget(self.activity_log, stretch=1)

        input_row = QHBoxLayout()
        self.text_input = QLineEdit()
        self.text_input.setPlaceholderText("Talk to FRIDAY privately…")
        self.text_input.returnPressed.connect(self._on_submit)
        self._send_button = QPushButton("Private")
        self._send_button.clicked.connect(self._on_submit)
        self._cloud_button = QPushButton("Ask AI")
        self._cloud_button.clicked.connect(self._on_cloud_submit)
        input_row.addWidget(self.text_input, stretch=1)
        input_row.addWidget(self._send_button)
        input_row.addWidget(self._cloud_button)
        layout.addLayout(input_row)

        action_row = QHBoxLayout()
        self._photo_button = QPushButton("Photo")
        self._photo_button.clicked.connect(self._on_photo)
        action_row.addWidget(self._photo_button)
        clear_button = QPushButton("Clear chat")
        clear_button.clicked.connect(self._on_clear_chat)
        action_row.addWidget(clear_button)
        self._share_knowledge = QCheckBox("Share relevant knowledge with next Ask AI")
        self._share_knowledge.setToolTip("Off by default. This may send selected saved facts or knowledge passages.")
        action_row.addWidget(self._share_knowledge)
        action_row.addStretch()
        layout.addLayout(action_row)

        self.setCentralWidget(central)
        self.setStyleSheet(_DARK_STYLESHEET)

    def _wire_events(self) -> None:
        self._bus.subscribe(EventType.RESPONSE_READY, self._on_response_ready)
        self._bus.subscribe(EventType.THINKING_STARTED, self._on_thinking_started)
        self._bus.subscribe(EventType.THINKING_FINISHED, self._on_thinking_finished)
        self._bus.subscribe(EventType.WAKE_WORD_DETECTED, self._on_wake_word)
        self._bus.subscribe(EventType.LISTENING_STARTED, self._on_listening_started)
        self._bus.subscribe(EventType.LISTENING_STOPPED, self._on_listening_stopped)
        self._bus.subscribe(EventType.TRANSCRIPT_READY, self._on_transcript_ready)
        self._bus.subscribe(EventType.TRANSCRIPT_FAILED, self._on_transcript_failed)
        self._bus.subscribe(EventType.SPEAKING_STARTED, self._on_speaking_started)
        self._bus.subscribe(EventType.SPEAKING_FINISHED, self._on_speaking_finished)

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

    async def _on_thinking_started(self, event: Event) -> None:
        self._busy = True
        for button in (self._send_button, self._cloud_button, self._photo_button):
            button.setEnabled(False)
        self.status_card.set_status("listening", "Thinking…")

    async def _on_thinking_finished(self, event: Event) -> None:
        self._busy = False
        for button in (self._send_button, self._cloud_button, self._photo_button):
            button.setEnabled(True)
        self._set_idle()

    def _set_idle(self) -> None:
        if self._voice_enabled:
            self.status_card.set_status("idle", 'Listening for wake word: "Friday"')
        else:
            self.status_card.set_status("disabled", "Text mode · ready")


    # --- event bus handlers (called on the asyncio/Qt loop thread) --------

    async def _on_wake_word(self, event: Event) -> None:
        self.status_card.set_status("listening", "Wake word detected — listening...")
        self.activity_log.add_entry("Wake word detected.", kind="info")

    async def _on_listening_started(self, event: Event) -> None:
        self.status_card.set_status("listening", "Listening for your command...")

    async def _on_listening_stopped(self, event: Event) -> None:
        self.status_card.set_status("idle", "Processing...")

    async def _on_transcript_ready(self, event: Event) -> None:
        text = event.payload.get("text", "")
        self.activity_log.add_entry(f"You (voice): {text}", kind="user")

    async def _on_transcript_failed(self, event: Event) -> None:
        self.activity_log.add_entry("Could not understand audio", kind="error")

    async def _on_speaking_started(self, event: Event) -> None:
        text = event.payload.get("text", "")
        self.status_card.set_status("speaking", "Speaking...")
        self.activity_log.add_entry(f"FRIDAY: {text}", kind="friday")

    async def _on_speaking_finished(self, event: Event) -> None:
        self._set_idle()


_DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #12161C;
    color: #E6E9EF;
    font-size: 13px;
}
#StatusCard {
    background-color: #1A1F27;
    border-radius: 12px;
    padding: 8px;
}
QListWidget {
    background-color: #171B22;
    border-radius: 8px;
    border: 1px solid #262C36;
    padding: 6px;
}
QLineEdit {
    background-color: #1A1F27;
    border: 1px solid #262C36;
    border-radius: 8px;
    padding: 8px;
    color: #E6E9EF;
}
QPushButton {
    background-color: #00D4FF;
    color: #06121A;
    border-radius: 8px;
    padding: 8px 18px;
    font-weight: bold;
}
QPushButton:hover {
    background-color: #33DDFF;
}
"""
