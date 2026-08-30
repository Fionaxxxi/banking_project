from fastapi.testclient import TestClient

from app import app
from agent.api.research_routes import get_app
from agent.research import ResearchApplication


def test_research_plan_approval_api_supports_edit_and_approve(auth_headers, monkeypatch):
    research = ResearchApplication()
    started: list[str] = []
    monkeypatch.setattr(research, "start", lambda research_id: started.append(research_id))
    app.dependency_overrides[get_app] = lambda: research
    client = TestClient(app)
    try:
        created = client.post(
            "/api/research/jobs",
            headers=auth_headers,
            json={"query": "收入趋势", "source_scope": ["local"], "require_approval": True},
        )
        assert created.status_code == 200
        job = created.json()
        assert job["status"] == "awaiting_approval"
        assert started == []

        approval = client.get(f"/api/research/jobs/{job['research_id']}/approval", headers=auth_headers)
        assert approval.status_code == 200
        assert approval.json()["approval_stage"] == "plan"

        revised = client.patch(
            f"/api/research/jobs/{job['research_id']}/plan",
            headers=auth_headers,
            json={"expected_version": 1, "objective": "收入与利润趋势"},
        )
        assert revised.status_code == 200
        assert revised.json()["plan"]["version"] == 2

        approved = client.post(
            f"/api/research/jobs/{job['research_id']}/approval/decisions",
            headers=auth_headers,
            json={"decision": "approve", "expected_version": 2, "comment": "同意"},
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "ready"
        assert started == [job["research_id"]]
    finally:
        app.dependency_overrides.clear()


def test_research_plan_version_conflict_and_reject(auth_headers):
    research = ResearchApplication()
    app.dependency_overrides[get_app] = lambda: research
    client = TestClient(app)
    try:
        job = client.post(
            "/api/research/jobs",
            headers=auth_headers,
            json={"query": "资本充足率", "require_approval": True},
        ).json()
        conflict = client.patch(
            f"/api/research/jobs/{job['research_id']}/plan",
            headers=auth_headers,
            json={"expected_version": 9, "objective": "错误版本"},
        )
        assert conflict.status_code == 409
        assert "plan_version_conflict" in conflict.text

        rejected = client.post(
            f"/api/research/jobs/{job['research_id']}/approval/decisions",
            headers=auth_headers,
            json={"decision": "reject", "expected_version": 1, "comment": "取消研究"},
        )
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "cancelled"
    finally:
        app.dependency_overrides.clear()


def test_chat_deep_research_stops_before_retrieval(auth_headers, monkeypatch):
    research = ResearchApplication()
    monkeypatch.setattr("agent.api.chat_routes.get_research_application", lambda: research)
    response = TestClient(app).post(
        "/api/chat",
        headers=auth_headers,
        json={"query": "分析收入趋势", "mode": "deep_research"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "clarification_required"
    assert body["trace_id"].startswith("research-")
    job = research._required(body["trace_id"])
    assert job.status == "awaiting_approval"
    assert job.evidence_ids == []
    assert job.request.require_evidence_approval is True
    assert job.request.require_report_approval is True
