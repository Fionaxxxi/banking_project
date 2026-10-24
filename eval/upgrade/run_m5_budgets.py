"""Real PostgreSQL concurrency and pre-call fail-closed resource checks."""
import json,time,sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
ROOT=Path(__file__).resolve().parents[2]
for folder in ('agent','toolset','data-persistence','data-pipeline'):sys.path.insert(0,str(ROOT/folder))
from agent.knowledge.runtime import catalog,current_manifest
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.research.resources import ResourceBudget,BudgetExceeded,active_budget,configure,reserve,usage,tool_reservation
from agent.research.schemas import ResearchJob,ResearchRequest
from agent.knowledge.models import SourceRef
out=ROOT/'datasets/m5_acceptance';state=json.loads((out/'live.json').read_text(encoding='utf-8'))
source=state['scopes']['personal']['source'];rid=state['run_id']+'-budget-'+str(int(time.time()))
ctx=AccessContext(tenant_id='default',user_id=state['run_id']+'-alice')
current_access_context.set(ctx);current_manifest.set({'sources':[source],'expires_at_ms':int(time.time()*1000)+60000})
job=ResearchJob(research_id=rid,request=ResearchRequest(query='budget test',user_id=ctx.user_id,tenant_id=ctx.tenant_id,
    knowledge_sources=[SourceRef.model_validate(source)],resource_budget=ResourceBudget(searches=3,output_tokens=100)))
configure(job);active_budget.set(rid);checks=[]
def mark(n,ok):checks.append(dict(name=n,passed=bool(ok)));assert ok,n
def attempt():
    try:reserve(searches=1);return True
    except BudgetExceeded:return False
with ThreadPoolExecutor(max_workers=10) as pool:
    results=list(pool.map(lambda c:c.run(attempt),[copy_context() for _ in range(10)]))
mark('concurrent-reservations-exactly-three',sum(results)==3)
mark('pg-never-overspends',usage(job)['used']['searches']==3)
try:reserve(vision_calls=1);raise AssertionError('unapproved vision accepted')
except BudgetExceeded as exc:mark('vision-before-call-denied',exc.resource=='vision_calls')
try:reserve(ocr_pages=1);raise AssertionError('unapproved OCR accepted')
except BudgetExceeded as exc:mark('ocr-before-call-denied',exc.resource=='ocr_pages')
before=usage(job)['used'].copy()
try:reserve(output_tokens=50,image_pixels=1);raise AssertionError('partial multi-resource accepted')
except BudgetExceeded:mark('multi-resource-reservation-atomic',usage(job)['used']==before)
try:tool_reservation('web_research',{});raise AssertionError('private web accepted')
except ValueError:mark('external-unbound-tool-denied',True)
from agent.llm.llm_client import LLMClient
from agent.config.settings import settings
old_retry=settings.LLM_MAX_RETRIES;settings.LLM_MAX_RETRIES=0
client=LLMClient();called=[]
client._coalesced_request=lambda *a:(called.append(True) or {'content':'test'})
try:client.chat([{'role':'user','content':'Do not call a model'}],max_tokens=101);raise AssertionError('tokens exceeded')
except BudgetExceeded:mark('token-budget-stops-transport',not called)
finally:settings.LLM_MAX_RETRIES=old_retry
reserve(output_tokens=100)
mark('failed-reservations-retain-ceiling',usage(job)['used']['output_tokens']==100)
job.request.resource_budget.input_tokens=0;configure(job)
try:client.chat([{'role':'user','content':'Input budget must block transport'}],max_tokens=1);raise AssertionError('input budget exceeded')
except BudgetExceeded as exc:mark('input-ceiling-stops-transport',exc.resource=='input_tokens' and not called)
(out/'budgets.json').write_text(json.dumps(dict(checks=checks,usage=usage(job)),indent=2),encoding='utf-8')
print(json.dumps({'checks':len(checks),'passed':all(c['passed'] for c in checks)}))
