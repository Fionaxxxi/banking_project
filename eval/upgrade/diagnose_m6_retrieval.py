"""Source-only diagnostics for failed consumed holdout cases, no model calls."""
import json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
for folder in ('agent','data-persistence','toolset','data-pipeline'):sys.path.insert(0,str(ROOT/folder))
from agent.authz.store import permission_store
from agent.authz.models import AccessContext
from agent.authz.context import current_access_context
from agent.knowledge.runtime import catalog,current_manifest
from agent.knowledge.models import SourceSelection
from toolset.tool_layer.registry import ToolRegistry

permission_store.upsert_user('m6-diagnostic','M6 diagnostic',tenant_id='default')
ctx=AccessContext(user_id='m6-diagnostic',tenant_id='default')
current_access_context.set(ctx)
sources=catalog().authorize(ctx,SourceSelection(mode='enterprise_only'))
current_manifest.set({'sources':sources,'expires_at_ms':int(time.time()*1000)+600000})
registry=ToolRegistry()
cases=json.loads((ROOT/'datasets/finance_en_v1/evaluation/benchmark_v1.json').read_text(encoding='utf-8'))['cases']
result={}
for case in cases:
    if case['id'] not in {'EN-022','EN-043','EN-048','EN-050'}:continue
    tool=registry.get_tool('search_documents')
    hits=tool.search(query=case['query'],top_k=5,mode='hybrid')
    result[case['id']]={'query':case['query'],'hits':hits}
    if case['id'] in {'EN-022','EN-048'}:
        result[case['id']]['tables']=registry.get_tool('search_tables').execute(query=case['query'],top_k=5)
(ROOT/'datasets/m6_acceptance'/('failed-retrieval-diagnostic-'+str(time.time_ns())+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print(json.dumps({key:{'hits':len(value['hits']),'tables':value.get('tables',{}).get('count')} for key,value in result.items()}))
