"""Read-time revalidation of actual model turns; mutate isolated fixture rows only."""
import json,time,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m5-memory-source-http','exec'))
from agent.knowledge import memory_v5
from agent.knowledge.runtime import current_manifest
out=ROOT/'datasets/m5_acceptance';d=json.loads((out/'live.json').read_text(encoding='utf-8'));run=d['run_id']
qa=json.loads((out/'questions.json').read_text(encoding='utf-8'));s=d['scopes']['personal']['source']
ctx=AccessContext(tenant_id='default',user_id=run+'-alice');current_access_context.set(ctx)
cat=catalog();sid=run+'-qa-personal';trace=qa['cases']['personal']['response']['trace_id'];checks=[]
def mark(n,ok):checks.append(dict(name=n,passed=bool(ok)));assert ok,n
f=expect('real-turn-source-fact',call('alice','/memory/items',dict(session_id=sid,category='source_fact',trace_id=trace)),201)
expect('confirm-real-turn',call('alice','/memory/items/'+f['item_id']+'/decision',dict(decision='confirm',expected_revision=f['revision'])),200)
current_manifest.set({'sources':[s],'expires_at_ms':int(time.time()*1000)+60000})
mark('actual-successful-turn-retained',any('125' in m['content'] for m in memory_v5.context(cat,ctx,sid)))
current_manifest.set({'sources':[d['scopes']['enterprise']['source']],'expires_at_ms':int(time.time()*1000)+60000})
mark('personal-fact-never-enters-enterprise-context',not memory_v5.context(cat,ctx,sid))
current_manifest.set(None)
mark('missing-manifest-never-injects-sourced-memory',not memory_v5.context(cat,ctx,sid))
current_manifest.set({'sources':[s],'expires_at_ms':int(time.time()*1000)+60000})
# Revoke the principal, then restore exactly; no content is read while inactive.
with cat.transaction() as cur:
    old=cur.execute('UPDATE users SET active=false WHERE tenant_id=%s AND user_id=%s RETURNING user_id',(ctx.tenant_id,ctx.user_id)).fetchone()
try:
    try:memory_v5.context(cat,ctx,sid);raise AssertionError('inactive principal accepted')
    except Exception as exc:mark('revoked-user-memory-denied',getattr(exc,'status_code',None) in {403,404})
finally:
    with cat.transaction() as cur:cur.execute('UPDATE users SET active=true WHERE tenant_id=%s AND user_id=%s',(ctx.tenant_id,ctx.user_id))
with cat.transaction() as cur:
    cur.execute('UPDATE knowledge_memory_items SET expires_at_ms=1 WHERE tenant_id=%s AND item_id=%s',(ctx.tenant_id,f['item_id']))
mark('expired-fact-not-returned',all(i['item_id']!=f['item_id'] for i in memory_v5.items(cat,ctx)))
expect('legacy-profile-stays-quarantined',call('alice','/chat/memory/profile'),409)
# Restore this test fact only so the later deletion gate exercises source
# invalidation rather than TTL. This never extends beyond the original 30 days.
with cat.transaction() as cur:cur.execute('UPDATE knowledge_memory_items SET expires_at_ms=%s WHERE tenant_id=%s AND item_id=%s',(int(time.time()*1000)+86400000,ctx.tenant_id,f['item_id']))
(out/'memory_sources.json').write_text(json.dumps(dict(checks=checks,fact=f,session_id=sid),indent=2),encoding='utf-8')
print(json.dumps({'checks':len(checks),'passed':all(c['passed'] for c in checks)}))
