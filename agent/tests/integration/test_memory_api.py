from fastapi.testclient import TestClient

from app import app
from agent.api.chat_routes import get_agent
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext


def test_clear_memory_api_purges_session(auth_headers) -> None:
    client = TestClient(app)
    # Access the agent memory instance
    agent = get_agent()
    session_id = "test-delete-session-123"

    identity = AccessContext(tenant_id="integration-tenant", user_id="integration-user")
    token = current_access_context.set(identity)
    try:
        agent.memory.add_message(session_id, "user", "Hello")
        agent.memory.add_message(session_id, "assistant", "Hi there")
        assert len(agent.memory.get_messages(session_id)) == 2
    finally:
        current_access_context.reset(token)

    # Call DELETE /api/chat/memory/{session_id}
    response = client.delete(f"/api/chat/memory/{session_id}", headers=auth_headers)

    assert response.status_code == 200
    res_data = response.json()
    assert res_data["status"] == "ok"
    assert res_data["session_id"] == session_id

    # Verify memory is cleared
    token = current_access_context.set(identity)
    try:
        assert agent.memory.get_messages(session_id) == []
    finally:
        current_access_context.reset(token)
