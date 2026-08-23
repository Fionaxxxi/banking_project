from datetime import datetime, timedelta, timezone

from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.memory.conversation_memory import InMemoryConversationMemory
from agent.memory.long_term import LongTermMemoryStore, MemoryNamespace


def ns(user="u1", session="s1"):
    return MemoryNamespace("tenant-a", user, session)


def test_profile_and_cross_session_recall(tmp_path):
    store = LongTermMemoryStore(tmp_path / "memory.db")
    store.remember_turn(ns(), "我是风险分析师，我关注资本充足率，我偏好简洁回答")
    profile = store.get_profile(ns(session="another"))
    assert "风险分析师" in profile["roles"]
    recalled = store.recall(ns(session="another"), "我的岗位和偏好", 5)
    assert any("风险分析师" in item["content"] for item in recalled)


def test_user_namespace_isolation(tmp_path):
    store = LongTermMemoryStore(tmp_path / "memory.db")
    store.remember(ns("alice"), "Alice private fact")
    assert store.list_facts(ns("alice"))
    assert store.list_facts(ns("bob")) == []


def test_fact_update_forget_and_expiry(tmp_path):
    store = LongTermMemoryStore(tmp_path / "memory.db")
    fact_id = store.remember(ns(), "first", fact_key="profile.role", category="role")
    store.remember(ns(), "second", fact_key="profile.role", category="role")
    row = store.list_facts(ns())[0]
    assert row["content"] == "second" and row["version"] == 2
    store.remember(ns(), "expired", fact_key="old",
                   expires_at=datetime.now(timezone.utc) - timedelta(days=1))
    assert store.cleanup_expired() == 1
    assert store.forget(ns(), fact_id) == 1
    assert store.list_facts(ns()) == []


def test_summary_and_context_injection(tmp_path):
    store = LongTermMemoryStore(tmp_path / "memory.db")
    memory = InMemoryConversationMemory(max_messages=10, long_term_store=store,
                                        summary_trigger_messages=4, summary_keep_messages=2)
    token = current_access_context.set(AccessContext(user_id="u1", tenant_id="tenant-a"))
    try:
        memory.save_turn("s1", "我是风险分析师", "好的")
        memory.save_turn("s1", "我偏好简洁回答", "已记住")
        context = memory.get_context_messages("s1", "我的偏好是什么")
        assert any(item["role"] == "system" and "摘要" in item["content"] for item in context)
        assert any("简洁" in item["content"] for item in context)
    finally:
        current_access_context.reset(token)


def test_same_session_is_isolated_by_identity(tmp_path):
    store = LongTermMemoryStore(tmp_path / "memory.db")
    memory = InMemoryConversationMemory(long_term_store=store)
    first = current_access_context.set(AccessContext(user_id="u1", tenant_id="tenant-a"))
    memory.add_message("same", "user", "u1 secret")
    current_access_context.reset(first)
    second = current_access_context.set(AccessContext(user_id="u2", tenant_id="tenant-a"))
    try:
        assert memory.get_messages("same") == []
    finally:
        current_access_context.reset(second)
