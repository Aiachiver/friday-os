from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from app.brain.providers.base import LLMProvider, LLMProviderError, LLMResponse, Message, ToolCall
from app.brain.router import ProviderRouter
from app.core.event_bus import Event, EventType
from app.core.orchestrator import Orchestrator


class FakeProvider(LLMProvider):
    def __init__(self, name, outcomes):
        self.name = name
        self.complete = AsyncMock(side_effect=outcomes)


class BrainResilienceTests(IsolatedAsyncioTestCase):
    async def test_unavailable_provider_respects_cooldown(self):
        bad = FakeProvider("bad", [LLMProviderError("rate limit", retry_after=60)])
        good = FakeProvider("good", [LLMResponse("one"), LLMResponse("two")])
        router = ProviderRouter([bad, good])
        messages = [Message("user", "hello")]
        self.assertEqual((await router.complete(messages)).content, "one")
        self.assertEqual((await router.complete(messages)).content, "two")
        self.assertEqual(bad.complete.await_count, 1)

    async def test_tool_followup_prefers_origin_provider(self):
        first = FakeProvider("first", [])
        second = FakeProvider("second", [LLMResponse("done")])
        router = ProviderRouter([first, second])
        messages = [Message("assistant", "", tool_calls=[ToolCall("id", "test", {}, "second")])]
        self.assertEqual((await router.complete(messages)).content, "done")
        self.assertEqual(first.complete.await_count, 0)

    def make_orchestrator(self, responses):
        brain = Mock()
        brain.complete = AsyncMock(side_effect=responses)
        memory = Mock()
        memory.get_conversation_history.return_value = []
        memory.relevant_facts_for.return_value = ["[memory/editor] VS Code"]
        tools = Mock()
        tools.get_specs.return_value = []
        tools.requires_confirmation.return_value = False
        tools.execute = AsyncMock(return_value={"success": True})
        bus = Mock()
        bus.publish = AsyncMock()
        tts = Mock()
        tts.speak = AsyncMock()
        return Orchestrator(bus, tts, Mock(), brain, memory, tools), brain, tools

    async def test_fast_greeting_never_calls_api(self):
        assistant, brain, tools = self.make_orchestrator([])
        await assistant._handle_transcript(Event(EventType.COMMAND_SUBMITTED, payload={"text": "Hi Friday"}))
        brain.complete.assert_not_awaited()
        tools.execute.assert_not_awaited()

    async def test_latest_user_and_memory_present_and_tool_effect_not_repeated(self):
        calls = [
            LLMResponse("", [ToolCall("1", "open_application", {"name": "spotify"})]),
            LLMResponse("", [ToolCall("2", "open_application", {"name": "spotify"})]),
            LLMResponse("Opened."),
        ]
        assistant, brain, tools = self.make_orchestrator(calls)
        await assistant._handle_transcript(Event(EventType.COMMAND_SUBMITTED, payload={"text": "open Spotify"}))
        tools.execute.assert_awaited_once_with("open_application", {"name": "spotify"})
        messages = brain.complete.await_args_list[0].args[0]
        self.assertIn("VS Code", messages[0].content)
        self.assertEqual(messages[1].content, "open Spotify")

    async def test_ambiguous_confirmation_never_executes(self):
        assistant, _, tools = self.make_orchestrator([])
        call = ToolCall("1", "delete_file", {"path": "example.txt"})
        assistant._pending_confirmation = {
            "messages": [Message("assistant", "", tool_calls=[call])],
            "tool_calls": [call],
        }
        await assistant._resolve_pending_confirmation("yesterday")
        tools.execute.assert_not_awaited()
