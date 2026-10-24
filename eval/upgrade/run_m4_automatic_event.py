"""Observe the deployed Dispatcher, without directly invoking reconciliation."""
from pathlib import Path
import json,time
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m4-event-helpers','exec'))
run='m4-20261023-a';out=ROOT/'datasets/m4_acceptance';s=json.loads((out/'real-builds.json').read_text());kid=s['scopes']['personal']['kb'];path=out/'automatic-event.json';state=json.loads(path.read_text()) if path.exists() else dict(checks=[])
def save():path.write_text(json.dumps(state,indent=2,default=str))
if 'document' not in state:
    state['document']=expect('event-upload',upload(kid,'automatic-event',b'# Historical reporting scope\n\nMeridian Bank UK used a calendar reporting period in 2023. A reporting period is the interval covered by a financial statement.\n',filename='historical-scope.md'),202);save()
wait_job(state['document']['job_id']);started=time.monotonic();row=None
for _ in range(150):
    with catalog().transaction() as cur:
        cur.execute("SELECT build_id,job_id,status FROM knowledge_wiki_builds WHERE tenant_id='default' AND kb_id=%s AND jsonb_array_length(manifest)=3 ORDER BY created_at DESC LIMIT 1",(kid,));row=cur.fetchone()
    if row:break
    time.sleep(1)
assert row,'Deployed Dispatcher did not schedule a new manifest';state['automatic_build']=row;save()
wait_job(row['job_id']);state['draft']=expect('automatic-draft',call('alice','/wiki/builds/'+row['build_id']),200)
r=state['draft']['result'];state['checks']=[dict(name='deployed-dispatcher-automatic-build',passed=True),dict(name='automatic-unchanged-page-reuse',passed=len(r['reused_page_hashes'])>=6),dict(name='automatic-new-revision-needs-review',passed=state['draft']['status']=='reviewing')]
save();assert all(c['passed'] for c in state['checks']);print(json.dumps(dict(passed=len(state['checks']),generated_candidates=r['generated_candidates'],usage=r.get('usage'))))
