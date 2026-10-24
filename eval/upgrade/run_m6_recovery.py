"""Real isolated object/index restore drill; never mutate business originals."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m6-http','exec'))
run='m6-recovery-20261023';out=ROOT/'datasets/m6_acceptance';statepath=out/'recovery.json'
state=json.loads(statepath.read_text(encoding='utf-8')) if statepath.exists() else {'checks':[],'scopes':{}}
checks=state['checks']

def save():
    statepath.write_text(json.dumps(state,indent=2,default=str),encoding='utf-8')

def mark(name,passed):
    checks.append({'name':name,'passed':bool(passed)});save();assert passed,name

def main():
    from agent.knowledge import index
    from pymilvus import utility
    cat=catalog()
    for scope in ('personal','enterprise'):
        admin=scope=='enterprise'
        basecall=call
        # The helper functions resolve this global at call time.
        def scoped(actor,*args,**kwargs):
            if actor=='alice':kwargs['admin']=admin
            return basecall(actor,*args,**kwargs)
        globals()['call']=scoped
        try:
            entry=state['scopes'].setdefault(scope,{})
            if 'kb' not in entry:
                entry['kb']=expect(scope+'-create',call('alice','/knowledge/libraries',
                    {'name':run+'-'+scope,'source_scope':scope,'idempotency_key':scope}),201)['knowledge_base_id'];save()
            content=b'# M6 isolated recovery bank\n\nRecovery Bank reported revenue of USD 187 million in 2025.\n'
            if 'upload' not in entry:
                entry['upload']=expect(scope+'-upload',upload(entry['kb'],scope+'-upload',content,filename='recovery.md'),202);save()
            wait_job(entry['upload']['job_id'])
            did=entry['upload']['document_id'];ctx=AccessContext(user_id=run+'-alice',tenant_id='default',roles=['admin'] if admin else [])
            body=expect(scope+'-read',call('alice','/knowledge/documents/'+did),200)
            source=body['source']
            with cat.transaction() as cur:
                _,_,version=cat.version(cur,ctx,did)
            # Restore an isolated copy through the actual object service.
            original=cat.objects.get_bytes(version['object_key'])
            key='m6-recovery/'+scope+'/restore-original.md'
            cat.objects.put_bytes(key,original);backup=cat.objects.get_bytes(key)
            cat.objects.delete(key)
            try:
                cat.objects.get_bytes(key)
                missing=False
            except Exception:
                missing=True
            mark(scope+'-object-loss-observed',missing)
            cat.objects.put_bytes(key,backup)
            mark(scope+'-object-restored-byte-exact',hashlib.sha256(cat.objects.get_bytes(key)).digest()==hashlib.sha256(original).digest())
            cat.objects.delete(key)
            projection=json.loads(cat.objects.get_bytes(version['projection_key']))
            directory=index.version_directory(version['version_id'],source['manifest_id']).resolve()
            mark(scope+'-index-namespace-isolated',index.root().resolve() in directory.parents
                 and source['knowledge_base_id']==entry['kb'] and source['document_id']==did)
            from pipeline.embedder import embed_texts
            vectors=embed_texts([c['text'] for c in projection['chunks']])
            build_source={**source,'version_id':version['version_id']}
            if not (directory/'bm25.pkl').exists():
                index.build(build_source,projection,vectors)
            lexical=(directory/'bm25.pkl').read_bytes()
            index.cleanup(version['version_id'],version['collection_name'],source['manifest_id'])
            mark(scope+'-index-loss-observed',not directory.exists() and not utility.has_collection(version['collection_name'],using='knowledge'))
            name,dimension=index.build(build_source,projection,vectors)
            mark(scope+'-index-manifest-restored',name==version['collection_name'] and dimension==version['dimension'])
            mark(scope+'-lexical-backup-retained',bool(lexical))
            for mode in ('bm25','vector','hybrid'):
                hits=index.search(source,version,projection,'Recovery Bank revenue 2025',mode,3)
                mark(scope+'-restored-'+mode,any('187' in hit['text'] for hit in hits))
            retry=expect(scope+'-replay-upload',upload(entry['kb'],scope+'-upload',content,filename='recovery.md'),202)
            mark(scope+'-idempotent-request-replay',retry==entry['upload'])
            expect(scope+'-foreign-tenant-denied',call('alice','/knowledge/documents/'+did,tenant='m6-other'),404)
            if scope=='personal':
                expect('private-bob-denied',call('bob','/knowledge/documents/'+did),404)
                expect('private-admin-denied',call('admin','/knowledge/documents/'+did,admin=True),404)
            result=expect(scope+'-delete',call('alice','/knowledge/libraries/'+entry['kb'],method='DELETE'),202)
            for jid in result['job_ids']:wait_job(jid)
            expect(scope+'-deleted-denied',call('alice','/knowledge/documents/'+did),404)
            mark(scope+'-index-reclaimed',not directory.exists() and not utility.has_collection(name,using='knowledge'))
            entry['cleaned']=True;save()
        finally:
            globals()['call']=basecall
    latest={c['name']:c for c in checks}
    state['final_passed']=all(c['passed'] for c in latest.values())
    state['retained_failed_attempts']=[c for c in checks if not c['passed']]
    save()
    print(json.dumps({'passed':state['final_passed'],'unique_checks':len(latest),'attempts':len(checks)}))

if __name__=='__main__':
    try:main()
    finally:save()
