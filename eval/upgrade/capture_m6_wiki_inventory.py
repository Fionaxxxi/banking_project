"""Inventory every fixture build, including timeout/model-change/reuse attempts."""
import json
import run_m6_live as live
cat=live.catalog();kids=[e['kb'] for e in live.state['scopes'].values()]
with cat.transaction() as cur:
    rows=cur.execute('SELECT b.build_id,b.kb_id,b.status,b.config,b.result->\'usage\' AS usage,b.error_code,j.status AS job_status,j.error_message,j.created_at,j.updated_at FROM knowledge_wiki_builds b JOIN platform_jobs j ON j.id=b.job_id WHERE b.kb_id=ANY(%s) ORDER BY j.created_at',(kids,)).fetchall()
(live.out/'wiki_jobs_final.json').write_text(json.dumps(rows,indent=2,default=str),encoding='utf-8')
print(json.dumps({'fixture_builds':len(rows),'provider_calls_reported':sum((r['usage'] or {}).get('provider_calls',0) for r in rows),'timeout_attempts':sum(r['error_message']=='wiki_provider_timeout_or_network' for r in rows)}))
