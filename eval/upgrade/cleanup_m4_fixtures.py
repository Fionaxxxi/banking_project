"""Delete only the three explicitly recorded isolated acceptance libraries."""
from pathlib import Path
import json
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text().split('\ntry:\n',1)[0],'m4-cleanup-helpers','exec'))
out=ROOT/'datasets/m4_acceptance';s=json.loads((out/'real-builds.json').read_text());public=json.loads((out/'public-source.json').read_text());checks=[];errors=[]
for scope,e,identity in [('personal',s['scopes']['personal'],'m4-20261023-a'),('enterprise',s['scopes']['enterprise'],'m4-20261023-a'),('public-copy',public,'m4-public-20261023')]:
    run=identity
    try:
        r=expect(scope+'-delete-isolated-library',call('alice','/knowledge/libraries/'+e['kb'],method='DELETE',admin=scope=='enterprise'),202)
        for jid in r.get('job_ids',[]):wait_job(jid)
        expect(scope+'-no-library-after-delete',call('alice','/knowledge/libraries/'+e['kb']+'/documents'),404)
    except Exception as exc:errors.append(dict(scope=scope,error=type(exc).__name__))
from agent.knowledge.wiki_service import reconcile
reconcile(catalog())
kids=[s['scopes']['personal']['kb'],s['scopes']['enterprise']['kb'],public['kb']]
with catalog().transaction() as cur:
    cur.execute('SELECT build_id,result,evidence,review,status FROM knowledge_wiki_builds WHERE kb_id=ANY(%s)',(kids,));rows=cur.fetchall()
    assert rows and all(r['result'] is None and r['evidence']=={} and r['review'] is None and r['status']=='stale' for r in rows)
    cur.execute('SELECT count(*) AS n FROM knowledge_wiki_projection p JOIN knowledge_wiki_builds b USING(tenant_id,build_id) WHERE b.kb_id=ANY(%s)',(kids,));assert cur.fetchone()['n']==0
checks.append(dict(name='deleted-source-derived-text-and-projection-purged',passed=True))
(out/'cleanup.json').write_text(json.dumps(dict(checks=checks,cleanup_errors=errors,purged_builds=len(rows)),indent=2));assert not errors,errors
print(json.dumps(dict(passed=len(checks),purged_builds=len(rows))))
