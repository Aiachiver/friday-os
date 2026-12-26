import asyncio
import base64
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from PIL import Image

from app.brain.providers.base import LLMProviderError, Message
from app.brain.providers.openai_compatible import OpenAICompatibleProvider
from app.core.privacy import (
    CloudScope,
    allows_cloud,
    allows_online_voice,
    cloud_permission,
    contains_likely_secret,
    is_loopback_url,
    is_sensitive_path,
    online_voice_permission,
)
from app.vision.image_encoding import encode_image_to_data_url
from app.voice.tts.pyttsx3_engine import Pyttsx3Engine, choose_female_voice
from app.voice.tts.edge_tts_engine import EdgeTTSEngine
from app.voice.tts.factory import FallbackTTSEngine


class PrivacyTests(TestCase):
    def test_credential_and_path_checks(self):
        self.assertTrue(contains_likely_secret('{"password": "example"}'))
        self.assertTrue(contains_likely_secret("GITHUB_TOKEN=example"))
        self.assertTrue(is_sensitive_path("C:/Users/Person/.env.local"))
        self.assertTrue(is_sensitive_path(r"\\server\share\photo.jpg"))
        self.assertFalse(is_sensitive_path("notes.txt"))
        self.assertTrue(is_loopback_url("http://127.0.0.1:11434/v1"))
        self.assertFalse(is_loopback_url("https://localhost.example.com"))
        self.assertFalse(is_loopback_url("https://localhost@example.com"))

    def test_voice_permission_is_independent_and_resets(self):
        with cloud_permission(CloudScope.TEXT):
            self.assertFalse(allows_online_voice())
            with online_voice_permission(True):
                self.assertTrue(allows_online_voice())
            self.assertFalse(allows_online_voice())

    def test_female_voice_selection(self):
        voices = [SimpleNamespace(id="david", name="David", gender="male"),
                  SimpleNamespace(id="zira", name="Microsoft Zira", gender=None)]
        self.assertEqual(choose_female_voice(voices), "zira")
        self.assertIsNone(choose_female_voice(voices[:1]))

    def test_photo_metadata_is_removed(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "photo.jpg"
            exif = Image.Exif()
            exif[270] = "personal description"
            Image.new("RGB", (20, 20), "red").save(path, exif=exif)
            data_url = encode_image_to_data_url(path)
            with Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1]))) as image:
                self.assertFalse(image.getexif())
                self.assertEqual(image.size, (20, 20))


class ProviderPrivacyTests(IsolatedAsyncioTestCase):
    def make_provider(self):
        provider = object.__new__(OpenAICompatibleProvider)
        provider.name = "groq"
        provider.model = "fake-model"
        provider.is_local = False
        provider.supports_tools = True
        create = AsyncMock(return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=[]))]
        ))
        provider.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        return provider, create

    async def test_adapter_denies_network_without_permission(self):
        provider, create = self.make_provider()
        with self.assertRaises(LLMProviderError):
            await provider.complete([Message("user", "private")])
        create.assert_not_awaited()

    async def test_text_permission_does_not_authorize_photos_or_secrets(self):
        provider, create = self.make_provider()
        with cloud_permission(CloudScope.TEXT):
            with self.assertRaises(LLMProviderError):
                await provider.complete([Message("user", "API_KEY=example")])
            with self.assertRaises(LLMProviderError):
                await provider.complete([Message("user", "photo", image_urls=["data:image/png;base64,x"])])
            response = await provider.complete([Message("user", "public message")])
        self.assertEqual(response.content, "ok")
        create.assert_awaited_once()

    async def test_context_isolated_across_tasks(self):
        ready = asyncio.Event()

        async def approved():
            with cloud_permission(CloudScope.TEXT):
                await ready.wait()
                return allows_cloud(has_images=False)

        task = asyncio.create_task(approved())
        self.assertFalse(allows_cloud(has_images=False))
        ready.set()
        self.assertTrue(await task)
        self.assertFalse(allows_cloud(has_images=False))



class VoicePrivacyTests(IsolatedAsyncioTestCase):
    async def test_private_speech_never_calls_edge(self):
        online = EdgeTTSEngine()
        offline = Pyttsx3Engine()
        with patch.object(online, "speak", new_callable=AsyncMock) as edge, patch.object(
            offline, "speak", new_callable=AsyncMock
        ) as sapi:
            await FallbackTTSEngine(online, offline).speak("private reply")
        edge.assert_not_awaited()
        sapi.assert_awaited_once()

    async def test_direct_edge_call_requires_voice_permission(self):
        with self.assertRaises(PermissionError):
            await EdgeTTSEngine().speak("private reply")
