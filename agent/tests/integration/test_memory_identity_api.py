from fastapi.testclient import TestClient
from app import app

def test_memory_profile_and_forget_are_current_user_scoped(auth_headers):
    from agent.agent import Agent

    client = TestClient(app)
    agent = Agent()
    client.app.dependency_overrides.clear()
    from agent.api.chat_routes import get_agent
    client.app.dependency_overrides[get_agent] = lambda: agent

    response = client.post("/api/chat", headers=auth_headers, json={
        "query": "我是风险分析师，请记住我重点关注净息差",
        "session_id": "profile-session",
    })
    assert response.status_code == 200
    profile = client.get("/api/chat/memory/profile", headers=auth_headers)
    assert profile.status_code == 200
    assert "风险分析师" in profile.json()["roles"]
    facts = client.get("/api/chat/memory/facts", headers=auth_headers).json()
    assert facts
    forgotten = client.delete(f"/api/chat/memory/facts/{facts[0]['id']}", headers=auth_headers)
    assert forgotten.json()["status"] == "ok"
