from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.authz.store import permission_store
from toolset.tool_layer.search_tool import SearchTool
from agent.tools.executor import ToolExecutor


class IgnoringBackend:
    def search(self, query, top_k, mode, filters):
        return [
            {"doc_id": "allowed", "chunk_text": "visible"},
            {"doc_id": "private", "chunk_text": "secret"},
        ]


def test_empty_acl_never_becomes_unfiltered(monkeypatch):
    tool = object.__new__(SearchTool)
    tool.backend = IgnoringBackend()
    monkeypatch.setattr(permission_store, "allowed_doc_ids_fail_closed", lambda *_: set())
    token = current_access_context.set(AccessContext(user_id="no-access", tenant_id="t1"))
    try:
        assert tool._search_internal("query", 5, "hybrid", {}) == []
    finally:
        current_access_context.reset(token)


def test_backend_results_receive_defense_in_depth_filter(monkeypatch):
    tool = object.__new__(SearchTool)
    tool.backend = IgnoringBackend()
    monkeypatch.setattr(permission_store, "allowed_doc_ids_fail_closed", lambda *_: {"allowed"})
    token = current_access_context.set(AccessContext(user_id="u1", tenant_id="t1"))
    try:
        rows = tool._search_internal("query", 5, "hybrid", {})
        assert [row["doc_id"] for row in rows] == ["allowed"]
    finally:
        current_access_context.reset(token)


def test_tool_timeout_thread_preserves_permission_context():
    executor = object.__new__(ToolExecutor)
    executor.timeout_ms = 1000
    token = current_access_context.set(AccessContext(user_id="thread-user", tenant_id="thread-tenant"))
    try:
        result = executor._run_with_timeout(
            lambda: ({"identity": current_access_context.get().user_id}, [])
        )
        assert result[0] == {"identity": "thread-user"}
    finally:
        current_access_context.reset(token)


def test_admin_role_is_forwarded_to_permission_store(monkeypatch):
    tool = object.__new__(SearchTool)
    tool.backend = IgnoringBackend()
    calls = []
    def allowed(*args, **kwargs):
        calls.append((args, kwargs))
        return {"allowed", "private"}
    monkeypatch.setattr(permission_store, "allowed_doc_ids_fail_closed", allowed)
    token = current_access_context.set(AccessContext(user_id="admin-user", tenant_id="t1", roles={"admin"}, permissions={"*"}))
    try:
        assert len(tool._search_internal("query", 5, "hybrid", {})) == 2
        assert calls[0][1] == {"tenant_admin": True}
    finally:
        current_access_context.reset(token)
