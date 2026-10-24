import json,time,sys
from pathlib import Path
ROOT=Path('/app') if Path('/app/agent').exists() else Path(__file__).resolve().parents[2]
for p in (ROOT,ROOT/'agent',ROOT/'toolset',ROOT/'data-persistence',ROOT/'data-pipeline'):sys.path.insert(0,str(p))
from agent.knowledge.runtime import current_manifest
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.tools.executor import ToolExecutor
from agent.tools.registry import ToolRegistryAdapter
from toolset.tool_layer.registry import ToolRegistry
d=json.loads((ROOT/'datasets/m5_acceptance/live.json').read_text(encoding='utf-8'))
ctx=AccessContext(tenant_id='default',user_id=d['run_id']+'-alice',permissions={'*'})
current_access_context.set(ctx);current_manifest.set({'sources':[d['scopes']['personal']['source']],'expires_at_ms':int(time.time()*1000)+60000})
r=ToolExecutor(ToolRegistryAdapter(ToolRegistry()),access_context=ctx).execute(tool_call_id='diagnose',tool_name='search_documents',arguments={'query':'Meridian Bank revenue net income 2025','top_k':3,'mode':'hybrid'},trace_id='m5-diagnostic')
print(json.dumps({'success':r.success,'error_code':r.error_code,'error_message':r.error_message,'evidence':len(r.evidence)}))
