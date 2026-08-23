from agent.agent import Agent
from agent.schemas.chat import ChatRequest
from agent.schemas.common import StatusCode
from toolset.tool_layer.search_tool import SearchTool


def test_no_evidence_response_is_user_friendly_and_reports_zero_hits(monkeypatch):
    monkeypatch.setattr(SearchTool, "search", lambda *args, **kwargs: [])

    response = Agent().chat(ChatRequest(query="请说明银行应关注哪些资本和流动性指标"))

    assert response.status == StatusCode.NO_RELEVANT_CONTEXT
    assert response.answer == ""
    assert "当前可访问的知识库和附件" in response.message
    assert "上传相关金融报告" in response.message
    assert "no_valid_evidence" not in response.message
    assert "bounded retrieval" not in response.message
    assert response.retrieval_metrics["hit_rate"] == 0
    assert response.retrieval_metrics["accepted_count"] == 0
    assert all(value == 0 for value in response.retrieval_metrics["source_hits"].values())
