"""Resumable M6 real-service acceptance. Only explicitly named fixtures are mutated."""
import json,time,sys,hashlib,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m6-http-helpers','exec'))
run='m6-release-20261023';out=ROOT/'datasets/m6_acceptance';out.mkdir(exist_ok=True)
statepath=out/'live.json'
state=json.loads(statepath.read_text(encoding='utf-8')) if statepath.exists() else dict(run_id=run,scopes={},checks=[])
checks=state['checks'];basecall=call;enterprise=False
def save():statepath.write_text(json.dumps(state,indent=2,default=str),encoding='utf-8')
def mark(name,ok,**detail):
    checks.append(dict(name=name,passed=bool(ok),**detail));save()
    assert ok,name
def call(actor,*a,**kw):
    if actor=='alice' and enterprise:kw['admin']=True
    return basecall(actor,*a,**kw)
def selection(scope):
    kb=state['scopes'][scope]['kb']
    return dict(mode='personal_only',personal_knowledge_base_ids=[kb]) if scope=='personal' else dict(mode='enterprise_only',enterprise_knowledge_base_ids=[kb])
def prepare():
    global enterprise
    output_tokens=int(sys.argv[sys.argv.index('--build-output-tokens')+1]) if '--build-output-tokens' in sys.argv else 3500
    assert 500<=output_tokens<=4000
    text=("# Meridian Bank M6 acceptance fixture\n\n"
        "Meridian Bank is a fictional financial institution used only for testing. "
        "In 2025, Meridian Bank reported revenue of USD 125 million and net income of USD 30 million.\n\n"
        "Liquidity coverage ratio (LCR) measures high-quality liquid assets against net cash outflows over a 30-day stress period. "
        "Meridian Bank reported an LCR of 142 percent in 2025.\n\n"
        "Common Equity Tier 1 (CET1) measures core bank capital. Meridian Bank reported a CET1 ratio of 14 percent in 2025.\n")
    for scope in ['personal','enterprise']:
        enterprise=scope=='enterprise';entry=state['scopes'].setdefault(scope,{})
        if 'kb' not in entry:
            entry['kb']=expect(scope+'-library',call('alice','/knowledge/libraries',dict(name=run+'-'+scope,source_scope=scope,idempotency_key=scope)),201)['knowledge_base_id'];save()
        if 'document' not in entry:
            entry['document']=expect(scope+'-upload',upload(entry['kb'],scope+'-upload',text.encode(),filename='m6-bank.md'),202);save()
        wait_job(entry['document']['job_id'])
        entry['source']=expect(scope+'-source',call('alice','/knowledge/documents/'+entry['document']['document_id']),200)['source'];save()
        before=expect(scope+'-unpublished-online',call('alice','/wiki/online/search',dict(query='Liquidity',source_selection=selection(scope))),200)
        mark(scope+'-no-unpublished-navigation',not before['items'] and bool(before['fallback']))
        if 'build' not in entry:
            entry['build']=expect(scope+'-build',call('alice','/wiki/builds',dict(knowledge_base_id=entry['kb'],idempotency_key='m6-build-'+scope,remote_processing_allowed=True,max_output_tokens=output_tokens)),202);save()
        elif '--retry-failed-build' in sys.argv and 'draft' not in entry:
            status=expect(scope+'-previous-job',call('alice','/jobs/'+entry['build']['job_id']),200)
            if status['status']=='failed':
                history=entry.setdefault('build_attempts',[]);history.append(dict(build=entry['build'],job=status));save()
                entry['build']=expect(scope+'-retry-build',call('alice','/wiki/builds',dict(knowledge_base_id=entry['kb'],idempotency_key='m6-build-'+scope+'-retry'+str(len(history)),remote_processing_allowed=True,max_output_tokens=output_tokens)),202);save()
        if 'draft' not in entry:
            wait_job(entry['build']['job_id'])
            entry['draft']=expect(scope+'-draft',call('alice','/wiki/builds/'+entry['build']['build_id']),200);save()
        mark(scope+'-real-build',entry['draft']['result']['usage']['provider_calls']==1)
    print(json.dumps({'phase':'prepared','checks':len(checks),'drafts':{k:len(v['draft']['result']['pages']) for k,v in state['scopes'].items()}}))

def publish():
    global enterprise
    reviews=json.loads((out/'semantic_reviews.json').read_text(encoding='utf-8'))
    for scope,e in state['scopes'].items():
        enterprise=scope=='enterprise';draft=e['draft'];review=reviews[scope];bid=e['build']['build_id']
        assert review['draft_sha256']==hashlib.sha256(json.dumps(draft,sort_keys=True).encode()).hexdigest() and review['passed']
        expect(scope+'-review',call('alice','/wiki/builds/'+bid+'/review',dict(expected_input_hash=draft['input_hash'],decision='approve',reason=review['rationale'])),200)
        expect(scope+'-publish',call('alice','/wiki/builds/'+bid+'/publish',dict(expected_generation=0)),200)
        hits=expect(scope+'-online',call('alice','/wiki/online/search',dict(query='Liquidity',source_selection=selection(scope))),200)
        mark(scope+'-online-navigation-not-evidence',bool(hits['items']) and not hits['citation_authority'])
        e['hits']=hits;save()
        expect(scope+'-cross-tenant-denied',call('alice','/wiki/online/search',dict(query='Liquidity',source_selection=selection(scope)),tenant=run+'-other'),404)
        if scope=='personal':
            expect('private-other-user-denied',call('bob','/wiki/online/search',dict(query='Liquidity',source_selection=selection(scope))),404)
            expect('private-admin-denied',call('admin','/wiki/online/search',dict(query='Liquidity',source_selection=selection(scope)),admin=True),404)
        else:
            reader=expect('enterprise-shared-reader',call('bob','/wiki/online/search',dict(query='Liquidity',source_selection=selection(scope))),200)
            mark('enterprise-reader-sees-publication',bool(reader['items']))
    save()

def memory():
    global enterprise
    enterprise=False
    from agent.knowledge import memory_v5
    from agent.authz.context import current_access_context
    from agent.knowledge.runtime import current_manifest
    cat=catalog();ctx=AccessContext(user_id=run+'-alice',tenant_id='default');sid=run+'-session-'+uuid4().hex[:8]
    sources=[state['scopes']['personal']['source']]
    access=current_access_context.set(ctx);manifest=current_manifest.set({'sources':sources,'expires_at_ms':int(time.time()*1000)+600000})
    try:
        for i in range(4):
            trace=sid+'-turn-'+str(i)
            cat.record_artifact(ctx,trace,sources,sid)
            with cat.transaction() as cur:
                cur.execute("INSERT INTO chat_history(trace_id,tenant_id,user_id,session_id,user_query,assistant_answer,status) VALUES(%s,%s,%s,%s,%s,%s,'success') ON CONFLICT(trace_id) DO NOTHING",(trace,ctx.tenant_id,ctx.user_id,sid,'What was revenue?','Revenue was USD 125 million in 2025.'))
        memory_v5.after_turn(cat,ctx,sid)
        context=memory_v5.context(cat,ctx,sid)
        mark('snapshot-and-persisted-tail',len(context)==7 and 'Source-bound prior context' in context[0]['content'])
        p=expect('memory-propose',call('alice','/memory/items',dict(session_id=sid,category='preference',content='M6 preference: answer in English.',ttl_days=30)),201)
        mark('proposed-memory-excluded',all('M6 preference' not in m['content'] for m in memory_v5.context(cat,ctx,sid)))
        expect('memory-other-user-decision',call('bob','/memory/items/'+p['item_id']+'/decision',dict(decision='confirm',expected_revision=p['revision'])),404)
        expect('memory-revision-conflict',call('alice','/memory/items/'+p['item_id']+'/decision',dict(decision='confirm',expected_revision='wrong')),409)
        expect('memory-confirm',call('alice','/memory/items/'+p['item_id']+'/decision',dict(decision='confirm',expected_revision=p['revision'])),200)
        mark('confirmed-preference-context',any('M6 preference' in m['content'] for m in memory_v5.context(cat,ctx,sid)))
        f=expect('fact-propose-from-server',call('alice','/memory/items',dict(session_id=sid,category='source_fact',trace_id=sid+'-turn-3')),201)
        expect('fact-content-forgery',call('alice','/memory/items',dict(session_id=sid,category='source_fact',trace_id=sid+'-turn-3',content='Profit was 999')),422)
        expect('fact-confirm',call('alice','/memory/items/'+f['item_id']+'/decision',dict(decision='confirm',expected_revision=f['revision'])),200)
        state['memory_fact']=f;state['session_id']=sid;save()
        # A failed turn must never enter Tail or revision compression.
        with cat.transaction() as cur:
            cur.execute("INSERT INTO chat_history(trace_id,tenant_id,user_id,session_id,user_query,assistant_answer,status) VALUES(%s,%s,%s,%s,'FAILED_SENTINEL','FAILED_SENTINEL','failed') ON CONFLICT(trace_id) DO NOTHING",(run+'-failed',ctx.tenant_id,ctx.user_id,sid))
        mark('failed-turn-excluded',all('FAILED_SENTINEL' not in m['content'] for m in memory_v5.context(cat,ctx,sid)))
        expect('session-invalidation',call('alice','/memory/sessions/'+sid+'/invalidate',{}),200)
        messages=memory_v5.context(cat,ctx,sid)
        mark('edit-clear-removes-source-tail-and-facts',all('125' not in m['content'] for m in messages) and all(x['item_id']!=f['item_id'] for x in memory_v5.items(cat,ctx)))
        expect('memory-revoke',call('alice','/memory/items/'+p['item_id']+'/decision',dict(decision='revoke',expected_revision=p['revision'])),200)
        mark('revoke-excludes-preference',not memory_v5.context(cat,ctx,sid))
    finally:current_manifest.reset(manifest);current_access_context.reset(access)
    save()

if __name__=='__main__':
    try:
        for attempt in range(90):
            try:
                with opener.open('http://127.0.0.1:8000/ready',timeout=2) as response:
                    if json.load(response)['status']=='ready':break
            except OSError:pass
            time.sleep(1)
        else:raise TimeoutError('Agent did not become ready')
        globals()[sys.argv[1]]()
    finally:save()
