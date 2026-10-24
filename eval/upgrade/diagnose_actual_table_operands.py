"""Read-only real retrieval diagnostic; no model generation and no substitutes."""
import json,sys
from pathlib import Path
for name in ('agent','toolset','data-pipeline','data-persistence'):sys.path.insert(0,'/app/'+name)
from agent.authz.models import AccessContext
from agent.authz.context import current_access_context
from tool_layer.registry import _build_default_search_tool
from tool_layer.business_tools import SearchTablesTool
current_access_context.set(AccessContext(user_id='m0-retrieval-diagnostic',tenant_id='default',permissions={'read','search'}))
data=SearchTablesTool(_build_default_search_tool()).execute(query='Activision Blizzard 2019 net revenues property and equipment net',metrics=['revenue','net revenues','property and equipment, net','PP&E'],years=[2018,2019])
out=Path('/app/datasets/finance_en_v1/evaluation/runs/en_m0_repair_v8');out.mkdir(exist_ok=True)
(out/'retrieval_diagnostic.json').write_text(json.dumps(data,indent=2)+'\n')
for row in data['tables']:print(row['table_id'],row.get('extraction_kind','structured_table'),row['score'],flush=True)
text=json.dumps(data)
assert all(value in text for value in ('6,489','253','282'))
print('Both original revenue and PPE operands returned; diagnosis passed',flush=True)
