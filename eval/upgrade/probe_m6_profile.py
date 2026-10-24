"""Probe actual HTTP rollout flags against the isolated published M6 fixtures."""
import argparse,json,hashlib,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m6-profile-http','exec'))
parser=argparse.ArgumentParser();parser.add_argument('--profile',choices=['direct','enterprise','personal','both'],required=True);args=parser.parse_args()
for attempt in range(90):
    try:
        with opener.open('http://127.0.0.1:8000/ready',timeout=2) as response:
            if json.load(response)['status']=='ready':break
    except OSError:pass
    time.sleep(1)
else:raise TimeoutError('Agent readiness unavailable after deployment')
out=ROOT/'datasets/m6_acceptance';state=json.loads((out/'live.json').read_text(encoding='utf-8'));run=state['run_id']
enabled={'enterprise':args.profile in ['enterprise','both'],'personal':args.profile in ['personal','both']}
checks=[];responses={}
for scope,entry in state['scopes'].items():
    flag='KNOWLEDGE_WIKI_'+scope.upper()+'_ONLINE'
    checks.append({'name':scope+'-actual-container-flag','passed':(os.getenv(flag)=='true')==enabled[scope]})
    selection={'mode':scope+'_only',scope+'_knowledge_base_ids':[entry['kb']]}
    response=expect(scope+'-online-probe',call('alice','/wiki/online/search',dict(query='Liquidity',source_selection=selection),admin=scope=='enterprise'),200)
    responses[scope]=response
    checks.append({'name':scope+'-published-navigation-follows-profile','passed':bool(response['items'])==enabled[scope] and not response['citation_authority'] and (enabled[scope] or bool(response['fallback']))})
    if scope=='personal':
        expect('other-user-private-denied',call('bob','/wiki/online/search',dict(query='Liquidity',source_selection=selection)),404)
    expect(scope+'-foreign-tenant-denied',call('alice','/wiki/online/search',dict(query='Liquidity',source_selection=selection),tenant=run+'-foreign'),404)
    checks.append({'name':scope+'-authorization-still-enforced','passed':True})
checks.append({'name':'catalog-safety-remains-enabled','passed':os.getenv('KNOWLEDGE_V2_ENABLED')=='true' and os.getenv('KNOWLEDGE_CATALOG_REQUIRED')=='true'})
record={'profile':args.profile,'protocol_sha256':hashlib.sha256((out/'frozen_protocol.json').read_bytes()).hexdigest(),'checks':checks,'passed':all(c['passed'] for c in checks),'responses':responses}
with (out/'profile-probes.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(record)+'\n')
print(json.dumps({'profile':args.profile,'passed':record['passed'],'checks':len(checks)}))
assert record['passed']
