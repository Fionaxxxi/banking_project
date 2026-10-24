"""Real retrieval smoke test for ACL intersection and named issuer scope."""
import json
from pathlib import Path
import sys
for folder in ('/app','/app/agent','/app/toolset','/app/data-persistence'):
    sys.path.insert(0,folder)
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.knowledge.runtime import request_scope
from agent.schemas.chat import ChatRequest
from toolset.tool_layer.registry import ToolRegistry

root=Path('/app');benchmark=json.loads((root/'datasets/finance_en_v1/evaluation/benchmark_v1.json').read_text())
cases={c['id']:c for c in benchmark['cases']}
# Existing active, server-registered synthetic workflow principal; never impersonate a business user.
identity='m1-workflow-ee03f1c2cf'
context=current_access_context.set(AccessContext(user_id=identity,tenant_id='default',roles={'analyst'},permissions={'read','search','tool:search_documents'}))
checks=[]
try:
    tool=ToolRegistry().get_tool('search_documents')
    for cid in ('EN-001','EN-013','EN-029'):
        case=cases[cid]
        with request_scope(ChatRequest(query=case['query'])):
            found=tool.search(case['query'],top_k=5,mode='hybrid')
        ids={r['doc_id'] for r in found}
        passed=bool(found) and ids<=set(case['expected_doc_ids'])
        checks.append(dict(name=cid+'-named-source-intersection',passed=passed,documents=sorted(ids)))
        if cid=='EN-001':
            text=' '.join(r['chunk_text'] for r in found)
            checks.append(dict(name='ticker-and-exchange-passage',passed='AXP' in text and 'New York Stock Exchange' in text))
finally:
    current_access_context.reset(context)
    out=root/'datasets/m1_acceptance/retrieval-scope.json';out.write_text(json.dumps({'checks':checks},indent=2))
print(json.dumps(checks));assert len(checks)==4 and all(c['passed'] for c in checks)
