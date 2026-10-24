import sys,json,time
from pathlib import Path
for d in ('agent','toolset','data-pipeline','data-persistence'):sys.path.insert(0,'/app/'+d)
from tool_layer.registry import _build_default_search_tool
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
current_access_context.set(AccessContext(user_id='diagnostic-evaluator',tenant_id='default',permissions={'read','search'}))
t=_build_default_search_tool();q='In American Express 2022 Form 10-K, what ticker and exchange are listed for its common shares?';f=t._apply_explicit_source_scope(q,{})
raw=t._search_internal(q,40,'hybrid',f); print('FILTER',f,flush=True)
print('RAW',[(x['chunk_index'],round(x['score'],4)) for x in raw],flush=True)
n=t._normalize_results(raw,f,0);r=t._rerank(q,n,'diagnostic')
print('RERANK',[(x['chunk_index'],round(x['score'],4),x['chunk_text'][:120]) for x in r[:10]],flush=True)
print('COVER',[(x['chunk_index'],round(x['score'],4)) for x in r if x['chunk_index']==4],flush=True)
