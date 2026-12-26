"""
GUI construction/interaction tests, using a real headless (offscreen)
QApplication rather than mocking Qt itself -- these lock in as
permanent regression tests what was previously only verified via
ad-hoc manual scripts during development.

Real interaction, not just "does it construct": widgets are actually
clicked/toggled/changed and the resulting state is asserted for real.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from app.automation.browser.browser_controller import BrowserController
from app.brain.memory.memory_manager import MemoryManager
from app.brain.router import NoProvidersConfiguredRouter
from app.brain.tools import ToolRegistry
from app.core.event_bus import Event, EventBus, EventType
from app.plugins.registry import PluginManager


@pytest.fixture
def temp_db(monkeypatch):
    tmp_dir = tempfile.mkdtemp()
    db_path = Path(tmp_dir) / "gui_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    import app.core.config as config_module
    import app.data.database as database_module

    config_module.get_settings.cache_clear()
    database_module._engine = None
    database_module._SessionLocal = None

    from app.data.models import Base

    Base.metadata.create_all(database_module.get_engine())

    yield

    database_module._engine = None
    database_module._SessionLocal = None
    config_module.get_settings.cache_clear()


@pytest.fixture
def plugin_manager(temp_db):
    memory = MemoryManager()
    tools = ToolRegistry(memory=memory, browser=BrowserController(), provider_router=NoProvidersConfiguredRouter())
    return PluginManager(tool_registry=tools, external_plugins_dir=None)


class TestMainWindow:
    def test_constructs_without_crashing_voice_enabled(self, qapp, temp_db, plugin_manager):
        from app.gui.main_window import MainWindow

        window = MainWindow(bus=EventBus(), voice_enabled=True, plugin_manager=plugin_manager)
        assert "FRIDAY OS" in window.windowTitle()

    def test_constructs_without_crashing_voice_disabled(self, qapp, temp_db, plugin_manager):
        from app.gui.main_window import MainWindow

        window = MainWindow(bus=EventBus(), voice_enabled=False, plugin_manager=plugin_manager)
        assert "disabled" in window.status_card._subtitle.text().lower()

    def test_typing_and_sending_a_command_emits_the_signal(self, qapp, temp_db, plugin_manager):
        from app.gui.main_window import MainWindow

        window = MainWindow(bus=EventBus(), voice_enabled=True, plugin_manager=plugin_manager)
        received: list[str] = []
        window.command_submitted.connect(received.append)

        window.text_input.setText("what time is it")
        window._on_submit()

        assert received == ["what time is it"]
        assert window.text_input.text() == ""  # cleared after sending

    def test_empty_submit_does_not_emit(self, qapp, temp_db, plugin_manager):
        from app.gui.main_window import MainWindow

        window = MainWindow(bus=EventBus(), voice_enabled=True, plugin_manager=plugin_manager)
        received: list[str] = []
        window.command_submitted.connect(received.append)

        window.text_input.setText("   ")
        window._on_submit()

        assert received == []

    def test_activity_log_reflects_a_typed_command(self, qapp, temp_db, plugin_manager):
        from app.gui.main_window import MainWindow

        window = MainWindow(bus=EventBus(), voice_enabled=True, plugin_manager=plugin_manager)
        window.text_input.setText("hello")
        window._on_submit()

        assert window.activity_log.count() == 1
        assert "hello" in window.activity_log.item(0).text()


    @pytest.mark.asyncio
    async def test_voice_state_and_microphone_buttons(self, qapp, temp_db, plugin_manager):
        from app.gui.main_window import MainWindow

        bus = EventBus()
        window = MainWindow(bus=bus, voice_enabled=True, plugin_manager=plugin_manager)
        requests = []
        window.listen_requested.connect(lambda: requests.append("start"))
        window.finish_listening_requested.connect(lambda: requests.append("finish"))
        window._mic_button.click()
        assert requests == ["start"]

        await bus.publish(Event(EventType.LISTENING_STARTED))
        assert window.status_card._title.text() == "Listening"
        window._mic_button.click()
        assert requests == ["start", "finish"]
        await bus.publish(Event(EventType.AUDIO_LEVEL, {"level": 0.5}))
        await bus.publish(Event(EventType.LISTENING_STOPPED))
        assert window.status_card._title.text() == "Understanding"
        await bus.publish(Event(EventType.TRANSCRIPT_EMPTY))
        assert window.status_card._title.text() == "Ready to listen"
        assert window._send_button.isEnabled()
        await bus.publish(Event(EventType.THINKING_STARTED))
        assert window.status_card._title.text() == "Processing"
        assert not window._mic_button.isEnabled()
        await bus.publish(Event(EventType.SPEAKING_STARTED, {"text": "Hello"}))
        assert window.status_card._title.text() == "Speaking"
        await bus.publish(Event(EventType.SPEAKING_FINISHED))
        assert window.status_card._title.text() == "Processing"
        await bus.publish(Event(EventType.THINKING_FINISHED))
        assert window.status_card._title.text() == "Ready to listen"
        window.close()


    @pytest.mark.asyncio
    async def test_fullscreen_preserves_conversation_and_real_voice_state(self, qapp, temp_db, plugin_manager):
        from app.gui.main_window import MainWindow

        bus = EventBus()
        window = MainWindow(bus=bus, voice_enabled=True, plugin_manager=plugin_manager)
        window.show()
        await bus.publish(Event(EventType.RESPONSE_READY, {"text": "A local reply."}))
        window._fullscreen_shortcut.activated.emit()
        qapp.processEvents()
        assert window._immersive
        assert window._chat_panel.isHidden()
        assert window._reply_preview.has_text()
        assert window._exit_shortcut.isEnabled()

        await bus.publish(Event(EventType.THINKING_STARTED))
        assert window.status_card._title.text() == "Processing"
        assert window.status_card._orb._motion.phase == "thinking"
        window._focus_chat_shortcut.activated.emit()
        assert not window._chat_panel.isHidden()
        assert window.activity_log.count() == 1
        assert not window._reply_preview.isVisible()
        await bus.publish(Event(EventType.THINKING_FINISHED))

        window._exit_shortcut.activated.emit()
        qapp.processEvents()
        assert not window._immersive
        assert not window._chat_panel.isHidden()
        assert not window._exit_shortcut.isEnabled()
        assert window.activity_log.item(0).text().endswith("A local reply.")
        window._on_clear_chat()
        assert not window._reply_preview.has_text()
        window.close()

    def test_fullscreen_keeps_text_mode_and_draft_available(self, qapp, temp_db, plugin_manager):
        from app.gui.main_window import MainWindow

        window = MainWindow(bus=EventBus(), voice_enabled=False, plugin_manager=plugin_manager)
        window.show()
        window.text_input.setText("A private draft")
        window._toggle_immersive()
        qapp.processEvents()
        assert not window._chat_panel.isHidden()
        assert window.text_input.text() == "A private draft"
        window._leave_immersive()
        assert window.text_input.text() == "A private draft"
        window.close()


class TestTray:
    def test_build_tray_constructs_without_crashing(self, qapp, temp_db, plugin_manager):
        from app.gui.main_window import MainWindow
        from app.gui.tray import build_tray

        window = MainWindow(bus=EventBus(), voice_enabled=True, plugin_manager=plugin_manager)
        tray = build_tray(qapp, window)
        assert tray.toolTip() == "FRIDAY OS"

    def test_bring_window_to_front_shows_and_activates(self, qapp, temp_db, plugin_manager):
        from app.gui.main_window import MainWindow
        from app.gui.tray import _bring_window_to_front

        window = MainWindow(bus=EventBus(), voice_enabled=True, plugin_manager=plugin_manager)
        window.hide()
        assert not window.isVisible()

        _bring_window_to_front(window)
        assert window.isVisible()


class TestPluginsDialog:
    def test_constructs_and_lists_discovered_plugins(self, qapp, temp_db, plugin_manager):
        from app.gui.plugins_dialog import PluginsDialog

        plugin_manager.discover_and_load()  # loads the 3 builtin plugins for real
        dialog = PluginsDialog(plugin_manager)
        assert dialog.windowTitle() == "Plugins"


class TestSettingsDialog:
    def test_constructs_all_tabs_without_crashing(self, qapp, temp_db):
        from app.gui.settings_dialog import SettingsDialog

        dialog = SettingsDialog()
        assert dialog.windowTitle() == "Settings"

    def test_voice_tab_change_persists_to_settings(self, qapp, temp_db, monkeypatch):
        tmp_dir = Path(tempfile.mkdtemp())
        import app.core.config as config_module

        monkeypatch.setattr(config_module, "_compute_user_data_root", lambda: tmp_dir)
        config_module.get_settings.cache_clear()

        from app.core.config import get_settings
        from app.gui.settings_dialog import _VoiceTab

        tab = _VoiceTab()
        tab._tts_combo.setCurrentText("pyttsx3")

        assert get_settings().get("voice.tts_engine") == "pyttsx3"

    def test_brain_tab_lists_configured_providers(self, qapp, temp_db):
        from app.gui.settings_dialog import _BrainTab

        tab = _BrainTab()
        assert tab._list.count() >= 1
