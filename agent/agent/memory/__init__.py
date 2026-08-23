from agent.config.settings import settings
from agent.memory.base import ConversationMemory
from agent.memory.conversation_memory import InMemoryConversationMemory
from agent.memory.long_term import LongTermMemoryStore, MemoryNamespace

_default_memory = InMemoryConversationMemory(
    max_messages=settings.MAX_MEMORY_MESSAGES,
    summary_trigger_messages=settings.MEMORY_SUMMARY_TRIGGER_MESSAGES,
    summary_keep_messages=settings.MEMORY_SUMMARY_KEEP_MESSAGES,
)


def get_default_memory() -> ConversationMemory:
    """Return the process-wide memory shared by request-scoped Agent objects."""

    return _default_memory


__all__ = [
    "ConversationMemory",
    "InMemoryConversationMemory",
    "get_default_memory",
    "LongTermMemoryStore",
    "MemoryNamespace",
]
