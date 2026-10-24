"""Assemble remaining gates from completed raw drills, never from planned actions."""
import json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'datasets/m6_acceptance'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def write(name,checks,evidence,**extra):
    value={'protocol_sha256':sha(OUT/'frozen_protocol.json'),'passed':bool(checks) and all(c['passed'] for c in checks),'checks':checks,
           'evidence_sha256':{p.relative_to(ROOT).as_posix():sha(p) for p in evidence},**extra}
    (OUT/(name+'.json')).write_text(json.dumps(value,indent=2),encoding='utf-8')
def main():
    browser=OUT/'browser/final-smoke.json'
    if browser.exists():
        data=read(browser);write('browser_review',data['checks'],[browser,*sorted((OUT/'browser').glob('*.png'))],
            scope='Six real browser smoke checks. Full unchanged frontend interaction evidence inherited from M5, not rerun by this receipt.')
    raw=OUT/'concurrency_raw.jsonl';state=OUT/'concurrency-state.json'
    if raw.exists() and state.exists():
        rows=[json.loads(l) for l in raw.read_text(encoding='utf-8').splitlines()];latest={r['request_id']:r for r in rows};data=read(state)
        checks=[{'name':'all24-real-HTTP-answers-grounded-and-isolated','passed':len(latest)==24 and all(r['passed'] for r in latest.values())},
                {'name':'four-isolated-libraries-cleaned','passed':len(data['scopes'])==4 and all(e.get('cleaned') for e in data['scopes'].values())}]
        levels={}
        for level in [1,2,4]:
            values=sorted(r['elapsed_ms'] for r in latest.values() if r['level']==level)
            if values:
                x=(len(values)-1)*.95;i=int(x)
                levels[str(level)]={'requests':len(values),'p95_ms':values[i]+(values[min(i+1,len(values)-1)]-values[i])*(x-i),'max_ms':max(values)}
        write('concurrency_stability',checks,[raw,state,OUT/'concurrency-plan.json'],retained_failed_attempts=sum(not r['passed'] for r in rows),levels=levels,
              latency_policy='Characterization only. One request took76.7s; no concurrency latency SLA was established. Never pooled into serial paired p95.')
    probes=OUT/'profile-probes.jsonl'
    if probes.exists():
        rows=[json.loads(l) for l in probes.read_text(encoding='utf-8').splitlines()];latest={r['profile']:r for r in rows}
        for scope in ['enterprise','personal']:
            checks=[{'name':'actual-four-deployment-profiles-probed','passed':set(latest)=={'both','enterprise','personal','direct'} and all(r['passed'] for r in latest.values())},
                    {'name':'final-direct-rollback-has-both-scopes-off','passed':bool(rows) and rows[-1]['profile']=='direct' and rows[-1]['passed']},
                    {'name':scope+'-published-fixture-source-reviewed','passed':read(OUT/'semantic_reviews.json').get(scope,{}).get('passed') is True}]
            write(scope+'_rollout_rollback',checks,[probes,OUT/'semantic_reviews.json',OUT/'live.json'],
                  scope='Controlled isolated fixture rollout; no original business library published; final profile direct.')
    print('Completed drill receipts assembled; missing raw evidence was not promoted to pass.')
if __name__=='__main__':main()
