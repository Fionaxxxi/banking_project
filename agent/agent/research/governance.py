from __future__ import annotations


def classify_failure(error: BaseException | str) -> str:
    text = str(error).lower()
    if any(token in text for token in ("permission", "forbidden", "unauthorized", "acl", "403")):
        return "permission"
    if any(token in text for token in ("budget", "quota", "rate limit", "429")):
        return "budget"
    if any(token in text for token in ("milvus", "retrieval", "embedding", "evidence", "bm25")):
        return "retrieval"
    if any(token in text for token in ("confluence", "feishu", "web search", "http 5", "external")):
        return "external_platform"
    if any(token in text for token in ("model", "llm", "token", "context length", "completion")):
        return "model"
    if any(token in text for token in ("postgres", "redis", "connection", "timeout", "network", "worker")):
        return "infrastructure"
    return "application"
