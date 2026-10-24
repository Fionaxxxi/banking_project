"""One bounded real transport check under the final input/output reservation hook."""
import json,time,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
for f in ('agent','data-persistence','data-pipeline','toolset'):sys.path.insert(0,str(ROOT/f))
from agent.knowledge.runtime import current_manifest
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.knowledge.models import SourceRef
from agent.research.schemas import ResearchRequest,ResearchJob
from agent.research.resources import ResourceBudget,configure,active_budget,usage,BudgetExceeded
from agent.llm.llm_client import LLMClient
from agent.config.settings import settings
out=ROOT/'datasets/m5_acceptance';d=json.loads((out/'live.json').read_text(encoding='utf-8'));source=json.loads((out/'invalidation.json').read_text(encoding='utf-8'))['current']
ctx=AccessContext(user_id=d['run_id']+'-alice',tenant_id='default');current_access_context.set(ctx);current_manifest.set({'sources':[source],'expires_at_ms':int(time.time()*1000)+120000})
limit=1024*(settings.LLM_MAX_RETRIES+1)
job=ResearchJob(research_id=d['run_id']+'-input-transport',request=ResearchRequest(query='transport ceiling',user_id=ctx.user_id,knowledge_sources=[SourceRef.model_validate(source)],resource_budget=ResourceBudget(input_tokens=10000,output_tokens=limit)))
configure(job);active_budget.set(job.research_id);start=time.monotonic()
response=LLMClient().chat([{'role':'user','content':'Reply with exactly READY.'}],max_tokens=1024)
state=dict(model=settings.LLM_MODEL,elapsed_ms=(time.monotonic()-start)*1000,response_content=response.get('content'),usage=usage(job),checks=[])
def mark(n,ok):state['checks'].append(dict(name=n,passed=bool(ok)));assert ok,n
mark('real-input-output-reservations',0<state['usage']['used']['input_tokens']<=10000 and state['usage']['used']['output_tokens']==limit)
mark('real-final-transport-response',bool(response.get('content') or response.get('reasoning_content')))
try:LLMClient().chat([{'role':'user','content':'Do not reach transport.'}],max_tokens=1);raise AssertionError('output cap not enforced')
except BudgetExceeded:mark('next-call-blocked-before-provider',True)
(out/'input_budget.json').write_text(json.dumps(state,indent=2),encoding='utf-8')
print(json.dumps({'checks':len(state['checks']),'passed':all(c['passed'] for c in state['checks'])}))
