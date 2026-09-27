from agent.research.governance import classify_failure


def test_failure_categories_cover_operational_domains():
    assert classify_failure("Milvus retrieval unavailable") == "retrieval"
    assert classify_failure("Redis connection timeout") == "infrastructure"
    assert classify_failure("Confluence HTTP 503") == "external_platform"
    assert classify_failure("permission denied by ACL") == "permission"
    assert classify_failure("LLM context length exceeded") == "model"
    assert classify_failure("tenant quota exceeded") == "budget"
