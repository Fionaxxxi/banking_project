"""Read-only adapter check against a preserved original M1 projection."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from agent.knowledge.runtime import catalog
from agent.authz.models import AccessContext
from agent.knowledge import wiki_service
cat=catalog();ctx=AccessContext(user_id='m4-20261023-a-alice',tenant_id='default')
with cat.transaction() as cur:
    doc,kb,v=cat.version(cur,ctx,'en-v1-financial-objects-readme');source=cat.ref(ctx,doc,kb,v)
data=wiki_service.evidence(cat,ctx,[source]);assert data and all(e['source']==source and e['text'] for e in data.values())
cat.validate_sources(ctx,[source])
out=Path(__file__).resolve().parents[2]/'datasets/m4_acceptance/original-adapter.json'
out.write_text(json.dumps(dict(checks=[dict(name='preserved-original-wiki-source-adapter',passed=True),dict(name='original-source-hash-current',passed=True)],manifest_id=source['manifest_id'],evidence_count=len(data),model_calls=0),indent=2))
print(json.dumps(dict(passed=2,evidence_count=len(data))))
