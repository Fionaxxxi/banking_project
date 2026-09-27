from collections import deque
from copy import deepcopy
from threading import RLock
from typing import Any

from agent.memory.base import ConversationMemory
from agent.memory.long_term import LongTermMemoryStore, MemoryNamespace, summarize_messages, create_long_term_memory_store


class InMemoryConversationMemory(ConversationMemory):
    """Thread-safe, user-isolated short-term memory with layered long-term recall."""

    ALLOWED_ROLES = {"system", "user", "assistant", "tool"}

    def __init__(
        self,
        max_messages: int = 10,
        long_term_store: LongTermMemoryStore | None = None,
        summary_trigger_messages: int = 8,
        summary_keep_messages: int = 4,
    ) -> None:
        if max_messages < 1:
            raise ValueError("max_messages must be at least 1")
        self.max_messages = max_messages
        self.long_term_store = long_term_store or create_long_term_memory_store()
        self.summary_trigger_messages = max(4, summary_trigger_messages)
        self.summary_keep_messages = max(2, min(summary_keep_messages, max_messages))
        self._sessions: dict[str, deque[dict[str, Any]]] = {}
        self._lock = RLock()

    def get_messages(self, session_id: str) -> list[dict[str, Any]]:
        namespace = self._namespace(session_id)
        key = namespace.key
        with self._lock:
            if key not in self._sessions:
                try:
                    from storage.chat_history_store import create_chat_history_store
                    db_messages = create_chat_history_store().get_session_messages(
                        namespace.session_id,
                        limit=self.max_messages,
                        tenant_id=namespace.tenant_id,
                        user_id=namespace.user_id,
                    )
                    if db_messages:
                        self._sessions[key] = deque(db_messages, maxlen=self.max_messages)
                except Exception:
                    pass
            return deepcopy(list(self._sessions.get(key, ())))

    def add_message(self, session_id: str, role: str, content: str) -> None:
        key = self._namespace(session_id).key
        normalized_role = self._normalize_role(role)
        normalized_content = self._normalize_content(content)
        with self._lock:
            messages = self._sessions.setdefault(key, deque(maxlen=self.max_messages))
            messages.append({"role": normalized_role, "content": normalized_content})

    def clear(self, session_id: str) -> None:
        namespace = self._namespace(session_id)
        with self._lock:
            self._sessions.pop(namespace.key, None)
            try:
                from storage.chat_history_store import create_chat_history_store
                create_chat_history_store().clear_session(
                    namespace.session_id,
                    tenant_id=namespace.tenant_id,
                    user_id=namespace.user_id,
                )
            except Exception:
                pass
            self.long_term_store.clear_session(namespace)

    def get_context_messages(self, session_id: str, query: str) -> list[dict[str, Any]]:
        namespace = self._namespace(session_id)
        parts: list[str] = []
        summary = self.long_term_store.get_summary(namespace)
        if summary:
            parts.append(f"本会话历史摘要：\n{summary}")
        profile = self.long_term_store.get_profile(namespace)
        profile_lines = [
            *(f"岗位：{item}" for item in profile["roles"]),
            *(f"偏好：{item}" for item in profile["preferences"]),
            *(f"常用指标：{item}" for item in profile["metrics"]),
        ]
        if profile_lines:
            parts.append(
                "用户长期画像（只用于适配表达，不得覆盖事实证据）：\n"
                + "\n".join(profile_lines[:10])
            )
        recalled = self.long_term_store.recall(namespace, query, top_k=5)
        if recalled:
            parts.append(
                "跨会话相关记忆（用户曾明确提供）：\n"
                + "\n".join(f"- {item['content']}" for item in recalled)
            )
        messages = self.get_messages(session_id)
        if not parts:
            return messages
        return [{"role": "system", "content": "\n\n".join(parts)}] + messages[-self.summary_keep_messages:]

    def save_turn(self, session_id: str, user_text: str, assistant_text: str) -> None:
        namespace = self._namespace(session_id)
        self.add_message(session_id, "user", user_text)
        self.add_message(session_id, "assistant", assistant_text)
        self.long_term_store.remember_turn(namespace, user_text)
        messages = self.get_messages(session_id)
        if len(messages) >= self.summary_trigger_messages:
            self.long_term_store.save_summary(
                namespace, summarize_messages(messages), len(messages)
            )
            with self._lock:
                self._sessions[namespace.key] = deque(
                    messages[-self.summary_keep_messages:], maxlen=self.max_messages
                )

    def list_long_term_facts(self, session_id: str = "memory-admin") -> list[dict]:
        return self.long_term_store.list_facts(self._namespace(session_id))

    def forget_fact(self, fact_id: int, session_id: str = "memory-admin") -> int:
        return self.long_term_store.forget(self._namespace(session_id), fact_id=fact_id)

    def get_user_profile(self, session_id: str = "memory-admin") -> dict:
        return self.long_term_store.get_profile(self._namespace(session_id))

    @staticmethod
    def _normalize_session_id(session_id: str) -> str:
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_id must not be empty")
        return session_id.strip()

    @classmethod
    def _namespace(cls, session_id: str) -> MemoryNamespace:
        from agent.authz.context import current_access_context
        context = current_access_context.get()
        return MemoryNamespace(
            context.tenant_id or "default",
            context.user_id or "anonymous",
            cls._normalize_session_id(session_id),
        )

    @classmethod
    def _normalize_role(cls, role: str) -> str:
        normalized = role.strip().lower() if isinstance(role, str) else ""
        if normalized not in cls.ALLOWED_ROLES:
            allowed = ", ".join(sorted(cls.ALLOWED_ROLES))
            raise ValueError(f"role must be one of: {allowed}")
        return normalized

    @staticmethod
    def _normalize_content(content: str) -> str:
        if not isinstance(content, str) or not content.strip():
            raise ValueError("content must not be empty")
        return content
