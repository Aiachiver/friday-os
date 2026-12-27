from time import monotonic
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from app.brain.providers.base import LLMProvider, LLMProviderError, LLMResponse, Message, ToolCall, ToolSpec
from app.brain.router import ProviderRouter
from app.core.event_bus import Event, EventType
from app.core.orchestrator import Orchestrator
from app.core.privacy import CloudScope, cloud_permission, cloud_scope


class FakeProvider(LLMProvider):
    def __init__(self, name, outcomes, *, local=False):
        self.name = name
        self.is_local = local
        self.complete = AsyncMock(side_effect=outcomes)


class BrainResilienceTests(IsolatedAsyncioTestCase):
    async def test_unavailable_provider_respects_cooldown(self):
        bad = FakeProvider("bad", [LLMProviderError("rate limit", retry_after=60)])
        good = FakeProvider("good", [LLMResponse("one"), LLMResponse("two")])
        router = ProviderRouter([bad, good])
        messages = [Message("user", "hello")]
        with cloud_permission(CloudScope.TEXT):
            self.assertEqual((await router.complete(messages)).content, "one")
            self.assertEqual((await router.complete(messages)).content, "two")
        self.assertEqual(bad.complete.await_count, 1)

    async def test_tool_followup_prefers_origin_provider(self):
        first = FakeProvider("first", [])
        second = FakeProvider("second", [LLMResponse("done")])
        router = ProviderRouter([first, second])
        messages = [Message("assistant", "", tool_calls=[ToolCall("id", "test", {}, "second")])]
        with cloud_permission(CloudScope.TEXT):
            self.assertEqual((await router.complete(messages)).content, "done")
        self.assertEqual(first.complete.await_count, 0)

    async def test_private_router_never_falls_back_to_cloud(self):
        local = FakeProvider("ollama", [LLMProviderError("local offline")], local=True)
        cloud = FakeProvider("groq", [LLMResponse("must not send")])
        router = ProviderRouter([local, cloud])
        with self.assertRaises(LLMProviderError):
            await router.complete([Message("user", "personal")])
        cloud.complete.assert_not_awaited()

    async def test_photo_has_one_cloud_attempt(self):
        first = FakeProvider("gemini", [LLMProviderError("unavailable")])
        second = FakeProvider("openai", [LLMResponse("must not send twice")])
        router = ProviderRouter([first, second])
        messages = [Message("user", "describe", image_urls=["data:image/png;base64,example"])]
        with cloud_permission(CloudScope.TEXT):
            with self.assertRaises(LLMProviderError):
                await router.complete(messages)
        first.complete.assert_not_awaited()
        with cloud_permission(CloudScope.PHOTO):
            with self.assertRaises(LLMProviderError):
                await router.complete(messages)
        first.complete.assert_awaited_once()
        second.complete.assert_not_awaited()

    def make_orchestrator(self, responses):
        brain = Mock()
        brain.has_local_provider = False
        brain.complete = AsyncMock(side_effect=responses)
        memory = Mock()
        memory.relevant_facts_for.return_value = ["[memory/editor] VS Code"]
        tools = Mock()
        tools.get_specs.return_value = [
            ToolSpec("open_application", "", {}),
            ToolSpec("read_file_content", "", {}),
            ToolSpec("get_current_datetime", "", {}),
        ]
        tools.requires_confirmation.return_value = False
        tools.execute = AsyncMock(return_value={"success": True, "text": "PRIVATE RESULT"})
        bus = Mock()
        bus.publish = AsyncMock()
        tts = Mock()
        tts.speak = AsyncMock()
        return Orchestrator(bus, tts, Mock(), brain, memory, tools), brain, memory, tools

    async def send(self, assistant, text, **options):
        await assistant._handle_transcript(
            Event(EventType.COMMAND_SUBMITTED, payload={"text": text, **options})
        )

    async def test_fast_greeting_never_calls_api(self):
        assistant, brain, memory, tools = self.make_orchestrator([])
        await self.send(assistant, "Hi Friday")
        brain.complete.assert_not_awaited()
        tools.execute.assert_not_awaited()
        memory.add_user_message.assert_not_called()

    async def test_private_text_and_memory_not_automatically_shared(self):
        assistant, brain, memory, _ = self.make_orchestrator([LLMResponse("hello")])
        await self.send(assistant, "My private journal")
        brain.complete.assert_not_awaited()
        await self.send(assistant, "explain algorithms", cloud=True)
        messages = brain.complete.await_args.args[0]
        combined = " ".join(message.content for message in messages)
        self.assertNotIn("My private journal", combined)
        self.assertNotIn("VS Code", combined)
        memory.relevant_facts_for.assert_not_called()
        memory.add_user_message.assert_not_called()
        memory.add_assistant_message.assert_not_called()
        self.assertEqual(cloud_scope(), CloudScope.NONE)

    async def test_knowledge_grant_is_single_turn(self):
        assistant, brain, _, _ = self.make_orchestrator([LLMResponse("VS Code"), LLMResponse("other")])
        await self.send(assistant, "what editor", cloud=True, share_knowledge=True)
        self.assertIn("VS Code", brain.complete.await_args.args[0][0].content)
        await self.send(assistant, "hello there", cloud=True)
        combined = " ".join(message.content for message in brain.complete.await_args.args[0])
        self.assertNotIn("VS Code", combined)
        self.assertNotIn("what editor", combined)

    async def test_approved_tool_result_stays_local_and_duplicate_executes_once(self):
        calls = [
            ToolCall("1", "read_file_content", {"path": "example.txt"}),
            ToolCall("2", "read_file_content", {"path": "example.txt"}),
        ]
        assistant, brain, _, tools = self.make_orchestrator([LLMResponse("", calls)])
        await self.send(assistant, "read example.txt", cloud=True)
        tools.execute.assert_not_awaited()
        await self.send(assistant, "yes")
        tools.execute.assert_awaited_once_with("read_file_content", {"path": "example.txt"})
        brain.complete.assert_awaited_once()
        self.assertNotIn("PRIVATE RESULT", str(assistant._cloud_history))

    async def test_ambiguous_or_expired_confirmation_never_executes(self):
        assistant, _, _, tools = self.make_orchestrator([])
        call = ToolCall("1", "delete_file", {"path": "example.txt"})
        assistant._pending_confirmation = {"tool_calls": [call], "expires": monotonic() + 30}
        await assistant._resolve_pending_confirmation("yesterday")
        assistant._pending_confirmation = {"tool_calls": [call], "expires": monotonic() - 1}
        await assistant._resolve_pending_confirmation("yes")
        tools.execute.assert_not_awaited()

    async def test_secret_blocked_before_cloud_and_tool_access(self):
        assistant, brain, _, tools = self.make_orchestrator([
            LLMResponse("", [ToolCall("1", "read_file_content", {"path": ".env"})])
        ])
        await self.send(assistant, "GROQ_API_KEY=example-secret", cloud=True)
        brain.complete.assert_not_awaited()
        await self.send(assistant, "read config", cloud=True)
        await self.send(assistant, "yes")
        tools.execute.assert_not_awaited()

    async def test_clear_discards_session_context_and_pending_action(self):
        assistant, _, _, _ = self.make_orchestrator([])
        assistant._cloud_history.append(Message("user", "approved earlier"))
        assistant._private_history.append(Message("user", "private"))
        assistant._pending_confirmation = {"tool_calls": [], "expires": monotonic() + 30}
        await assistant._clear_chat(Event(EventType.CHAT_CLEARED))
        self.assertEqual(assistant._cloud_history, [])
        self.assertEqual(assistant._private_history, [])
        self.assertIsNone(assistant._pending_confirmation)


    async def test_private_photo_does_not_call_ai_or_save_chat(self):
        assistant, brain, memory, _ = self.make_orchestrator([])
        with patch("app.vision.private_photo.inspect_photo", return_value="local OCR") as inspect:
            await assistant._handle_photo(Event(EventType.PHOTO_SUBMITTED, payload={
                "path": "example.jpg", "cloud": False,
            }))
        inspect.assert_called_once_with("example.jpg")
        brain.complete.assert_not_awaited()
        memory.add_user_message.assert_not_called()
        memory.add_assistant_message.assert_not_called()

    async def test_private_command_uses_tools_not_cloud_ai(self):
        assistant, brain, _, tools = self.make_orchestrator([])
        await self.send(assistant, "open Chrome")
        tools.execute.assert_awaited_once_with("open_application", {"name": "chrome"})
        brain.complete.assert_not_awaited()

    async def test_private_delete_still_needs_confirmation(self):
        assistant, brain, _, tools = self.make_orchestrator([])
        await self.send(assistant, "delete file example.txt")
        tools.execute.assert_not_awaited()
        await self.send(assistant, "no")
        tools.execute.assert_not_awaited()
        brain.complete.assert_not_awaited()

    async def test_direct_private_command_protects_credentials(self):
        assistant, brain, _, tools = self.make_orchestrator([])
        await self.send(assistant, "read file .env", cloud=True)
        tools.execute.assert_not_awaited()
        brain.complete.assert_not_awaited()

    async def test_session_voice_cloud_never_includes_private_history(self):
        assistant, brain, _, tools = self.make_orchestrator([LLMResponse("AI answer")])
        assistant.set_voice_cloud_session(True)
        await self.send(assistant, "private typed journal")
        await assistant._handle_transcript(Event(EventType.TRANSCRIPT_READY, {
            "text": "private local journal",
        }))
        brain.complete.assert_not_awaited()
        await assistant._handle_transcript(Event(EventType.TRANSCRIPT_READY, {
            "text": "explain recursion",
        }))
        brain.complete.assert_awaited_once()
        combined = " ".join(message.content for message in brain.complete.await_args.args[0])
        self.assertNotIn("private typed journal", combined)
        self.assertNotIn("private local journal", combined)
        tools.execute.assert_not_awaited()
        await assistant._clear_chat(Event(EventType.CHAT_CLEARED))
        self.assertFalse(assistant._voice_cloud_session)
