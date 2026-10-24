"""Small availability probe; never print endpoint or authorization material."""
import json,os,urllib.request,urllib.error
from datetime import datetime, timezone
from pathlib import Path
body=dict(model=os.environ['LLM_MODEL'],enable_thinking=True,max_tokens=16,messages=[dict(role='user',content='Reply OK.')])
request=urllib.request.Request(os.environ['LLM_API_BASE'].rstrip('/')+'/chat/completions',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+os.environ['LLM_API_KEY'],'Content-Type':'application/json'})
result=dict(model=body['model'])
try:
    with urllib.request.urlopen(request,timeout=30) as response:
        result.update(http_status=response.status,available=True)
except urllib.error.HTTPError as exc:
    data=json.loads(exc.read());error=data.get('error',{})
    result.update(http_status=exc.code,available=False,error_code=error.get('code'),error_type=error.get('type'),message=str(error.get('message',''))[:500])
except Exception as exc:result.update(available=False,error_type=type(exc).__name__)
path=Path('/app/datasets/m3_acceptance')/('text-service-probe-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json');path.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result))
