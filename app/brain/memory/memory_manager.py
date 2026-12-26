from __future__ import annotations

from typing import Any

from app.brain.memory.retrieval import KnowledgeBase, Passage, retrieve
from app.brain.providers.base import Message
from app.core.config import get_settings
from app.data.database import get_session
from app.data.repositories.conversation_repository import ConversationRepository
from app.data.repositories.memory_repository import MemoryRepository
from app.utils.logger import get_logger

log = get_logger(__name__)

class MemoryManager:
    def __init__(self, *, load_history: bool = True) -> None:
        settings = get_settings()

        self._max_turns = settings.get("memory.short_term_turns", 20)
        self._long_term_enabled = settings.get(
            "memory.long_term_enabled", True
        )

        self._knowledge = KnowledgeBase(settings.user_data_root / "knowledge")
        self._rag_documents_enabled = settings.get("memory.rag_documents_enabled", True)
        self._rag_top_k = max(1, min(10, int(settings.get("memory.rag_top_k", 5))))
        self._rag_budget = max(400, min(6000, int(settings.get("memory.rag_max_chars", 2200))))

        with get_session() as session:
            repo = ConversationRepository(session)
            conversation = repo.get_or_create_active_conversation()
            self._conversation_id = conversation.id

        self._buffer: list[Message] = []
        if load_history:
            self._load_recent_history()

    def _load_recent_history(self) -> None:
        with get_session() as session:
            repo = ConversationRepository(session)
            recent = repo.get_recent_messages(
                self._conversation_id,
                limit=self._max_turns,
            )

        self._buffer = [
            Message(role=message.role, content=message.content)
            for message in recent
            if message.role in ("user", "assistant")
        ]

        log.info(
            "Loaded {} prior turns for conversation #{}",
            len(self._buffer),
            self._conversation_id,
        )

    def add_user_message(self, text: str) -> None:
        self._append(Message(role="user", content=text))

    def add_assistant_message(self, text: str) -> None:
        self._append(Message(role="assistant", content=text))

    def _append(self, message: Message) -> None:
        self._buffer.append(message)

        if len(self._buffer) > self._max_turns:
            self._buffer = self._buffer[-self._max_turns:]

        with get_session() as session:
            ConversationRepository(session).add_message(
                self._conversation_id,
                role=message.role,
                content=message.content,
            )

    def get_conversation_history(self) -> list[Message]:
        return list(self._buffer)

    def relevant_facts_for(self, query: str) -> list[str]:
        passages: list[Passage] = []
        if self._long_term_enabled:
            with get_session() as session:
                facts = MemoryRepository(session).get_all_facts()
                passages.extend(
                    Passage(f"memory/{fact.category}/{fact.key}", fact.value[:700])
                    for fact in facts
                )
        if self._rag_documents_enabled:
            passages.extend(self._knowledge.passages())
        return retrieve(query, passages, self._rag_top_k, self._rag_budget)

    def remember_fact(
        self,
        category: str,
        key: str,
        value: str,
    ) -> dict[str, Any]:
        with get_session() as session:
            MemoryRepository(session).upsert_fact(
                category,
                key,
                value,
            )

        log.info("Remembered fact [{}] {}", category, key)

        return {
            "success": True,
            "category": category,
            "key": key,
            "value": value,
        }

    def forget_fact(
        self,
        category: str,
        key: str,
    ) -> dict[str, Any]:
        with get_session() as session:
            deleted = MemoryRepository(session).delete_fact(
                category,
                key,
            )

        if not deleted:
            return {
                "success": False,
                "error": f"No fact found for {category}/{key}",
            }

        return {
            "success": True,
            "category": category,
            "key": key,
        }

    def all_facts_summary(self) -> list[str]:
        with get_session() as session:
            facts = MemoryRepository(session).get_all_facts()

        return [
            f"{fact.category}: {fact.key} = {fact.value}"
            for fact in facts
        ]
