"""One bounded remote request; no hidden retries or credential-bearing errors."""
import json
import os
import urllib.request
import urllib.error


def provider_timeout():
    value=float(os.getenv('WIKI_LLM_TIMEOUT_SECONDS','120'))
    if not 1<=value<=180:raise ValueError('wiki_provider_timeout_budget')
    return value


def provider_thinking():
    return os.getenv('WIKI_LLM_ENABLE_THINKING',os.getenv('LLM_ENABLE_THINKING','false'))=='true'


def propose(prompt, model, max_tokens, timeout_seconds=None, thinking=None):
    timeout=provider_timeout() if timeout_seconds is None else float(timeout_seconds)
    if not 1<=timeout<=180:raise ValueError('wiki_provider_timeout_budget')
    payload=dict(model=model,messages=[dict(role='user',content=prompt)],temperature=0,
                 max_tokens=max_tokens,enable_thinking=provider_thinking() if thinking is None else bool(thinking))
    request=urllib.request.Request(os.environ['LLM_API_BASE'].rstrip('/')+'/chat/completions',
        data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+os.environ['LLM_API_KEY'],'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(request,timeout=timeout) as response:
            # Bound response bytes independently of the provider's token promise.
            raw=response.read(256001)
        if len(raw)>256000:raise ValueError('wiki_provider_response_budget')
        obj=json.loads(raw);content=obj['choices'][0]['message']['content']
        if not isinstance(content,str):raise ValueError('wiki_provider_format')
        usage={k:v for k,v in obj.get('usage',{}).items() if k in {'prompt_tokens','completion_tokens','total_tokens'} and isinstance(v,int)}
        return content,dict(provider_calls=1,usage_status='reported' if usage else 'unavailable',**usage)
    except urllib.error.HTTPError as exc:
        if exc.code in {401,403}:raise ValueError('wiki_provider_access_or_quota') from None
        raise ValueError('wiki_provider_error') from None
    except (TimeoutError,OSError):raise ValueError('wiki_provider_timeout_or_network') from None
