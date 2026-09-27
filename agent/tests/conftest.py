import base64
import hashlib
import hmac
import json
import os
import pytest
import sys
import time
from types import ModuleType, SimpleNamespace
from pathlib import Path

# Unit/integration tests use explicit temporary SQLite adapters unless a test
# opts into the real PostgreSQL contract suite.
os.environ.setdefault("AUTHZ_STORE_BACKEND", "sqlite")
os.environ.setdefault("CHAT_STORE_BACKEND", "sqlite")
os.environ.setdefault("MEMORY_STORE_BACKEND", "sqlite")
os.environ.setdefault("DOCUMENT_INGESTION_MODE", "sync")

# Add agent and project root folders to sys.path
agent_dir = Path(__file__).resolve().parent.parent
project_root = agent_dir.parent

dependency_dirs = [
    agent_dir,
    project_root,
    project_root / "data-pipeline",
    project_root / "data-persistence",
    project_root / "toolset",
]
for dependency_dir in dependency_dirs:
    if str(dependency_dir) not in sys.path:
        sys.path.insert(0, str(dependency_dir))


@pytest.fixture
def auth_headers():
    """A valid analyst identity for integration tests of protected APIs."""
    from agent.config.settings import settings

    def encode(value):
        return base64.urlsafe_b64encode(
            json.dumps(value, separators=(",", ":")).encode()
        ).decode().rstrip("=")

    now = int(time.time())
    header = encode({"alg": "HS256", "typ": "JWT"})
    payload = encode({
        "sub": "integration-user",
        "tenant_id": "integration-tenant",
        "roles": ["analyst"],
        "permissions": ["read", "search", "research"],
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "iat": now,
        "exp": now + 300,
    })
    unsigned = f"{header}.{payload}"
    signature = base64.urlsafe_b64encode(
        hmac.new(settings.JWT_SECRET.encode(), unsigned.encode(), hashlib.sha256).digest()
    ).decode().rstrip("=")
    return {"Authorization": f"Bearer {unsigned}.{signature}"}

# Persistence is optional for Agent unit tests. Provide an import-only fallback
# when pymilvus is not installed; retrieval calls remain explicitly mocked.
try:
    import pymilvus  # noqa: F401
except ModuleNotFoundError:
    pymilvus_stub = ModuleType("pymilvus")
    pymilvus_stub.connections = SimpleNamespace()
    pymilvus_stub.utility = SimpleNamespace()
    pymilvus_stub.Collection = object
    pymilvus_stub.CollectionSchema = object
    pymilvus_stub.FieldSchema = object
    pymilvus_stub.DataType = SimpleNamespace()
    sys.modules["pymilvus"] = pymilvus_stub


@pytest.fixture(autouse=True)
def mock_llm_client_chat(monkeypatch, request):
    """Automatically mocks LLMClient.chat for all tests to keep them hermetic and mock-free in prod."""
    # Retry tests replace the network primitive themselves and need to execute
    # the real client control flow without making an external request.
    if request.node.get_closest_marker("real_llm_client"):
        return
    from agent.llm.llm_client import LLMClient

    def mock_chat(self, messages, tools=None):
        # Simulate LLM tool calling and final response loop
        has_tool_response = any(msg.get("role") == "tool" for msg in messages)

        if tools and not has_tool_response:
            user_query = ""
            for msg in reversed(messages):
                if msg.get("role") == "user":
                    user_query = msg.get("content", "")
                    break
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_mock_123",
                        "type": "function",
                        "function": {
                            "name": "search_documents",
                            "arguments": json.dumps({"query": user_query})
                        }
                    }
                ]
            }

        return {
            "role": "assistant",
            "content": (
                "根据检索到的文档，我们发现以下规则：\n"
                "[1] 这是第一个文档段落。\n"
                "[2] 这是第二个测试说明段落。\n"
                "这些文档非常清晰地展示了项目要求。"
            )
        }

    monkeypatch.setattr(LLMClient, "chat", mock_chat)


@pytest.fixture(autouse=True)
def mock_search_tool(monkeypatch):
    """Keep Agent tests independent of the optional local embedding runtime."""
    from toolset.tool_layer.search_tool import SearchTool

    def mock_search(
        self,
        query,
        top_k=5,
        mode="hybrid",
        filters=None,
        min_score=0.0,
        trace_id=None,
    ):
        return [
            {
                "doc_id": "doc-001",
                "chunk_id": "doc-001::chunk_0",
                "chunk_index": 0,
                "chunk_text": "这是第一个文档段落。",
                "title": "测试文档一",
                "source_url": "https://example.com/doc-001",
                "score": 0.92,
            },
            {
                "doc_id": "doc-002",
                "chunk_id": "doc-002::chunk_0",
                "chunk_index": 0,
                "chunk_text": "这是第二个测试说明段落。",
                "title": "测试文档二",
                "source_url": "https://example.com/doc-002",
                "score": 0.88,
            },
        ][:top_k]

    monkeypatch.setattr(SearchTool, "search", mock_search)


@pytest.fixture(autouse=True)
def mock_sqlite_db_path(monkeypatch, tmp_path, request):
    """Redirects the SQLite database to a temporary location for tests to ensure cleanliness."""
    if request.node.get_closest_marker("no_storage"):
        return

    from storage.chat_history_store import ChatHistoryStore
    db_file = tmp_path / "test_chat_history.db"
    
    # Override initializer to use our temporary test database path
    original_init = ChatHistoryStore.__init__
    def patched_init(self, db_path=None):
        original_init(self, db_path=str(db_file))
        
    monkeypatch.setattr(ChatHistoryStore, "__init__", patched_init)

