"""Independent structural replay of reviewed historical build revisions."""
import json,hashlib
from pathlib import Path
from agent.knowledge.runtime import catalog
from pipeline.wiki.compiler import Candidate,compile_pages
ROOT=Path(__file__).resolve().parents[2];out=ROOT/'datasets/m4_acceptance'
reviews=json.loads((out/'semantic_reviews.json').read_text());records=[]
for label,review in reviews.items():
    with catalog().transaction() as cur:
        cur.execute('SELECT * FROM knowledge_wiki_builds WHERE build_id=%s',(review['build_id'],));row=cur.fetchone()
    assert row and review['passed'] and review['review_authority']=='User-delegated Codex semantic/source review'
    proposals=[{k:c[k] for k in Candidate.model_fields} for c in row['result']['candidates']]
    recompiled=compile_pages(proposals,row['evidence'],row['config'])
    assert recompiled['pages']==row['result']['pages']
    claims=0
    for page in row['result']['pages']:
        assert page['source_dependencies'] and all(s['knowledge_base_id']==row['kb_id'] and s['source_scope']==row['config']['scope'] for s in page['source_dependencies'])
        for c in page['claims']:
            claims+=1
            for ref in c['evidence_refs']:
                evidence=row['evidence'][ref['evidence_id']]
                assert evidence['text'][ref['start']:ref['end']]==c['text']
                assert evidence['source'] in c['dependencies'] and evidence['source'] in page['source_dependencies']
    records.append(dict(label=label,build_id=row['build_id'],pages=len(row['result']['pages']),claims=claims,passed=True,
                        manifest=row['manifest'],config=row['config'],evidence=row['evidence'],result=row['result']))
(out/'claim-audit.json').write_text(json.dumps(dict(records=records,exact_support=1.0,dependency_completeness=1.0,passed=True,note='Historical fixture revisions, some deliberately revoked/deleted after acceptance checks. Exact extraction and delegated semantic reading, not independent claims or a holdout statistic.'),indent=2))
print(json.dumps(dict(reviewed_builds=len(records),claims=sum(r['claims'] for r in records))))
