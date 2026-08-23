from agent.agent import Agent
from agent.schemas.chat import Citation


def citation(doc_id: str, url: str) -> Citation:
    return Citation(citation_id=1, title=doc_id, source_url=url, doc_id=doc_id, chunk_id=f"{doc_id}-1", score=.8)


def test_retrieval_metrics_classifies_enterprise_sources():
    citations = [
        citation("local-1", "https://local-document/local-1"),
        citation("upload-1", "upload://tenant/upload-1/a.pdf"),
        citation("conf-1", "https://company.atlassian.net/wiki/x"),
        citation("feishu-123", "https://company.feishu.cn/wiki/y"),
    ]
    metrics = Agent._build_retrieval_metrics(citations, retrieval_count=5, top_k=5, mode="hybrid")
    assert metrics["hit_rate"] == 1
    assert metrics["citation_utilization"] == .8
    assert metrics["source_hits"] == {"local": 1, "attachment": 1, "confluence": 1, "feishu": 1, "web": 0}


def test_retrieval_metrics_caps_rate_and_handles_no_hits():
    assert Agent._build_retrieval_metrics([], 0, 5, "vector")["hit_rate"] == 0
    assert Agent._build_retrieval_metrics([], 8, 5, "vector")["hit_rate"] == 1
