import io
import pytest
from urllib.error import HTTPError

from agent.llm.llm_client import LLMClient

pytestmark = pytest.mark.real_llm_client


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return b'{"choices":[{"message":{"role":"assistant","content":"ok"}}]}'


def test_llm_retries_transient_connection_error(monkeypatch):
    calls = {"count": 0}

    def fake_urlopen(*_args, **_kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise ConnectionResetError("closed")
        return _Response()

    monkeypatch.setattr("agent.llm.llm_client.urlopen", fake_urlopen)
    monkeypatch.setattr("agent.llm.llm_client.time.sleep", lambda _seconds: None)
    response = LLMClient().chat([{"role": "user", "content": "test"}])
    assert response["content"] == "ok"
    assert calls["count"] == 2


def test_llm_does_not_retry_non_transient_http_error(monkeypatch):
    calls = {"count": 0}

    def fake_urlopen(*_args, **_kwargs):
        calls["count"] += 1
        raise HTTPError("https://example.invalid", 401, "unauthorized", {}, io.BytesIO())

    monkeypatch.setattr("agent.llm.llm_client.urlopen", fake_urlopen)
    monkeypatch.setattr("agent.llm.llm_client.time.sleep", lambda _seconds: None)
    from agent.errors.exceptions import LLMError
    with pytest.raises(LLMError, match="HTTP 401"):
        LLMClient().chat([{"role": "user", "content": "test"}])
    assert calls["count"] == 1
