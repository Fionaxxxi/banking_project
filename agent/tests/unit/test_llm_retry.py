import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from urllib.error import HTTPError

from agent.llm.llm_client import LLMClient

pytestmark = pytest.mark.real_llm_client


@pytest.mark.parametrize('default,explicit,expected',[(None,None,None),(False,None,False),(True,None,True),(False,True,True),(True,False,False)])
def test_thinking_default_and_explicit_override_reach_transport(monkeypatch,default,explicit,expected):
    import json
    from agent.llm import llm_client
    monkeypatch.setattr(llm_client.settings,'LLM_ENABLE_THINKING',default)
    payloads=[]
    def request(_self,_endpoint,payload,_headers,_key):
        payloads.append(json.loads(payload));return {'content':'ok'}
    monkeypatch.setattr(LLMClient,'_coalesced_request',request)
    LLMClient(enable_thinking=explicit).chat([{'role':'user','content':'Facts'}])
    if expected is None:assert 'enable_thinking' not in payloads[0]
    else:assert payloads[0]['enable_thinking'] is expected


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


def test_identical_concurrent_requests_share_one_remote_call(monkeypatch):
    calls = {"count": 0}
    entered = threading.Event()
    release = threading.Event()
    lock = threading.Lock()

    def fake_urlopen(*_args, **_kwargs):
        with lock:
            calls["count"] += 1
        entered.set()
        assert release.wait(timeout=2)
        return _Response()

    monkeypatch.setattr("agent.llm.llm_client.urlopen", fake_urlopen)
    client = LLMClient()
    messages = [{"role": "user", "content": "same request"}]
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(client.chat, messages) for _ in range(5)]
        assert entered.wait(timeout=1)
        time.sleep(0.05)
        release.set()
        results = [future.result(timeout=2) for future in futures]

    assert [result["content"] for result in results] == ["ok"] * 5
    assert calls["count"] == 1

def test_circuit_breaker_opens_and_recovers(monkeypatch):
    from agent.errors.exceptions import LLMError
    from agent.llm import llm_client

    clock = {"now": 100.0}
    calls = {"count": 0}

    def failing_urlopen(*_args, **_kwargs):
        calls["count"] += 1
        raise ConnectionResetError("provider unavailable")

    monkeypatch.setattr(llm_client.settings, "LLM_CIRCUIT_BREAKER_ENABLED", True)
    monkeypatch.setattr(llm_client.settings, "LLM_CIRCUIT_FAILURE_THRESHOLD", 2)
    monkeypatch.setattr(llm_client.settings, "LLM_CIRCUIT_RECOVERY_SECONDS", 10)
    monkeypatch.setattr(llm_client.settings, "LLM_MAX_RETRIES", 0)
    monkeypatch.setattr(llm_client.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(llm_client, "urlopen", failing_urlopen)
    llm_client._LLM_CIRCUIT.reset()
    client = LLMClient()

    with pytest.raises(LLMError, match="provider unavailable"):
        client.chat([{"role": "user", "content": "failure one"}])
    with pytest.raises(LLMError, match="provider unavailable"):
        client.chat([{"role": "user", "content": "failure two"}])
    with pytest.raises(LLMError, match="circuit is open"):
        client.chat([{"role": "user", "content": "blocked"}])
    assert calls["count"] == 2

    clock["now"] = 111.0
    monkeypatch.setattr(llm_client, "urlopen", lambda *_args, **_kwargs: _Response())
    assert client.chat([{"role": "user", "content": "probe"}])["content"] == "ok"
    llm_client._LLM_CIRCUIT.reset()


def test_non_retryable_http_error_does_not_open_circuit(monkeypatch):
    from agent.errors.exceptions import LLMError
    from agent.llm import llm_client

    calls = {"count": 0}

    def unauthorized(*_args, **_kwargs):
        calls["count"] += 1
        raise HTTPError("https://example.invalid", 401, "unauthorized", {}, io.BytesIO())

    monkeypatch.setattr(llm_client.settings, "LLM_CIRCUIT_BREAKER_ENABLED", True)
    monkeypatch.setattr(llm_client.settings, "LLM_CIRCUIT_FAILURE_THRESHOLD", 1)
    monkeypatch.setattr(llm_client.settings, "LLM_MAX_RETRIES", 0)
    monkeypatch.setattr(llm_client, "urlopen", unauthorized)
    llm_client._LLM_CIRCUIT.reset()
    client = LLMClient()

    for index in range(2):
        with pytest.raises(LLMError, match="HTTP 401"):
            client.chat([{"role": "user", "content": f"unauthorized {index}"}])
    assert calls["count"] == 2
    llm_client._LLM_CIRCUIT.reset()
