from pathlib import Path
import json,time
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m4-helpers','exec'))
run='m4-20261023-a';path=ROOT/'datasets/m4_acceptance/real-builds.json';state=json.loads(path.read_text())
basecall=call;enterprise=False
def call(actor,*args,**kwargs):
 if actor=='alice' and enterprise:kwargs['admin']=True
 return basecall(actor,*args,**kwargs)
for _ in range(100):
 try:
  with opener.open('http://127.0.0.1:8000/ready',timeout=2) as r:
   if r.status==200:break
 except OSError:pass
 time.sleep(1)
for scope,e in state['scopes'].items():
 enterprise=scope=='enterprise'
 if e.get('compiler_revision')==2:continue
 e.setdefault('superseded_drafts',[]).append(e['draft'])
 b=expect('recompile-submit',call('alice','/wiki/builds',dict(knowledge_base_id=e['kb'],idempotency_key=scope+'-compiler2',remote_processing_allowed=True)),202)
 wait_job(b['job_id']);e['build']=b;e['draft']=expect('recompiled',call('alice','/wiki/builds/'+b['build_id']),200);e['compiler_revision']=2
 assert e['draft']['result']['generated_candidates']==0
 path.write_text(json.dumps(state,indent=2),encoding='utf-8')
 print(scope,'recompiled from retained candidates; no model calls',flush=True)
