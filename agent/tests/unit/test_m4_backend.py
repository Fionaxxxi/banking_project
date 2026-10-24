import json
from io import BytesIO
from urllib.error import HTTPError
import pytest
from agent.knowledge import wiki_backend


@pytest.mark.parametrize('code,label',[(403,'wiki_provider_access_or_quota'),(500,'wiki_provider_error')])
def test_provider_error_is_sanitized_and_never_retried(monkeypatch,code,label):
    monkeypatch.setenv('LLM_API_BASE','https://example.invalid/v1');monkeypatch.setenv('LLM_API_KEY','secret-do-not-log')
    calls=[]
    def fail(*a,**k):
        calls.append(True);raise HTTPError('private-endpoint',code,'secret body',{},BytesIO(b'secret'))
    monkeypatch.setattr(wiki_backend.urllib.request,'urlopen',fail)
    with pytest.raises(ValueError,match=label):wiki_backend.propose('source','model',500)
    assert len(calls)==1


@pytest.mark.parametrize('configured,frozen,expected,thinking',[('120',None,120,False),('180',60,60,True)])
def test_request_and_actual_usage_bounded(monkeypatch,configured,frozen,expected,thinking):
    monkeypatch.setenv('WIKI_LLM_TIMEOUT_SECONDS',configured)
    monkeypatch.setenv('LLM_API_BASE','https://example.invalid/v1');monkeypatch.setenv('LLM_API_KEY','key');monkeypatch.setenv('LLM_ENABLE_THINKING','true')
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,limit):
            assert limit==256001
            return json.dumps(dict(choices=[dict(message=dict(content='{"candidates":[]}'))],usage=dict(prompt_tokens=10,completion_tokens=20,secret='ignored'))).encode()
    def open_(request,timeout):
        body=json.loads(request.data)
        assert timeout==expected and body['max_tokens']==500 and body['enable_thinking'] is thinking
        return Response()
    monkeypatch.setattr(wiki_backend.urllib.request,'urlopen',open_)
    monkeypatch.setenv('WIKI_LLM_ENABLE_THINKING','false' if thinking else 'true')
    _,usage=wiki_backend.propose('source','model',500,timeout_seconds=frozen,thinking=thinking)
    assert usage==dict(provider_calls=1,usage_status='reported',prompt_tokens=10,completion_tokens=20)


@pytest.mark.parametrize('value',['0','181','nan','inf'])
def test_invalid_timeout_rejected_before_any_remote_request(monkeypatch,value):
    monkeypatch.setenv('WIKI_LLM_TIMEOUT_SECONDS',value)
    monkeypatch.setattr(wiki_backend.urllib.request,'urlopen',lambda *a,**k:pytest.fail('invalid budget reached provider'))
    with pytest.raises(ValueError,match='wiki_provider_timeout_budget'):
        wiki_backend.propose('source','model',500)
