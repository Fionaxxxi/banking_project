"""Read current automatically rebuilt fixture revisions without discarding history."""
import json
import run_m6_live as live
cat=live.catalog();inventory=[]
for scope,entry in live.state['scopes'].items():
    live.enterprise=scope=='enterprise'
    with cat.transaction() as cur:
        rows=cur.execute('SELECT build_id,job_id,status,config,result,error_code FROM knowledge_wiki_builds WHERE kb_id=%s ORDER BY created_at DESC',(entry['kb'],)).fetchall()
    inventory.extend(dict(scope=scope,**r) for r in rows)
    row=next(r for r in rows if r['status']=='reviewing' and r['config']['model_id']=='qwen3.8-max' and r['config']['thinking']=='false')
    if row['build_id']!=entry['build']['build_id']:
        entry.setdefault('draft_history',[]).append({'build':entry['build'],'draft':entry.get('draft')})
        entry['build']={'build_id':row['build_id'],'job_id':row['job_id']}
        entry['draft']=live.expect(scope+'-refreshed-reviewing-draft',live.call('alice','/wiki/builds/'+row['build_id']),200)
live.save()
(live.out/'wiki_build_inventory.json').write_text(json.dumps(inventory,indent=2),encoding='utf-8')
print(json.dumps({'current_drafts':{k:len(e['draft']['result']['pages']) for k,e in live.state['scopes'].items()},'retained_builds':len(inventory)}))
