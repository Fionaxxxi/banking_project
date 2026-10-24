from pathlib import Path
import json,time
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m4-public-helpers','exec'))
run='m4-public-20261023';out=ROOT/'datasets/m4_acceptance/public-source.json';state=json.loads(out.read_text()) if out.exists() else dict(checks=[])
def save():out.write_text(json.dumps(state,indent=2,default=str),encoding='utf-8')
for _ in range(90):
 try:
  with opener.open('http://127.0.0.1:8000/ready',timeout=2) as r:
   if r.status==200:break
 except OSError:pass
 time.sleep(1)
if 'kb' not in state:state['kb']=expect('public-copy-library',call('alice','/knowledge/libraries',dict(name=run,idempotency_key=run)),201)['knowledge_base_id'];save()
if 'document' not in state:state['document']=expect('public-copy-upload',upload(state['kb'],'original',(ROOT/'datasets/finance_en_v1/originals/financial-objects-readme.md').read_bytes(),filename='financial-objects-readme.md'),202);save()
wait_job(state['document']['job_id'])
if 'build' not in state:state['build']=expect('public-copy-build',call('alice','/wiki/builds',dict(knowledge_base_id=state['kb'],idempotency_key='public-build',remote_processing_allowed=True)),202);save()
wait_job(state['build']['job_id']);state['draft']=expect('public-copy-draft',call('alice','/wiki/builds/'+state['build']['build_id']),200);state['checks']=checks;save()
print(json.dumps(dict(pages=len(state['draft']['result']['pages']),usage=state['draft']['result']['usage'],skipped=state['draft']['result']['skipped'])),flush=True)
