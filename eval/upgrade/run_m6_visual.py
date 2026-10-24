"""One real visual observation through the M6 executor reservation boundary."""
import json,time,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m6-vision-http','exec'))
from agent.research.resources import ResourceBudget,configure,active_budget,usage
from agent.research.schemas import ResearchJob,ResearchRequest,ResearchTask
from agent.research.visual_observations import await_observation
from agent.research.agent_loop import ResearchTaskAgent
from agent.knowledge.runtime import current_manifest
from agent.knowledge.models import SourceRef
from agent.tools.executor import ToolExecutor
from agent.tools.registry import ToolRegistryAdapter
from toolset.tool_layer.registry import ToolRegistry
from agent.evidence.store import EvidenceStore
out=ROOT/'datasets/m6_acceptance';fixtures=json.loads((out/'live.json').read_text(encoding='utf-8'));run=fixtures['run_id'];kb=fixtures['scopes']['personal']['kb']
path=out/'visual.json';state=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'checks':[]};checks=state['checks']
def save():path.write_text(json.dumps(state,indent=2),encoding='utf-8')
def mark(n,ok):checks.append(dict(name=n,passed=bool(ok)));save();assert ok,n
if 'kb' not in state:
    state['kb']=expect('separate-visual-library',call('alice','/knowledge/libraries',dict(name=run+'-visual',source_scope='personal',idempotency_key='m6-visual-library')),201)['knowledge_base_id'];save()
kb=state['kb']
if 'document' not in state:
    state['document']=expect('research-visual-upload',upload(kb,'m6-visual-pdf',(ROOT/'datasets/m3_acceptance/browser/chart.pdf').read_bytes(),filename='m6-research-chart.pdf'),202);save()
wait_job(state['document']['job_id']);did=state['document']['document_id']
source=expect('research-visual-current',call('alice','/knowledge/documents/'+did),200)['source']
policy=expect('research-vision-policy',call('alice','/knowledge/libraries/'+kb+'/vision-policy'),200)
if not policy['remote_allowed']:expect('research-vision-consent',call('alice','/knowledge/libraries/'+kb+'/vision-policy',dict(remote_allowed=True,expected_revision=policy['revision']),method='PUT'),200)
ctx=AccessContext(user_id=run+'-alice',tenant_id='default',permissions={'*'});current_access_context.set(ctx)
current_manifest.set({'sources':[source],'expires_at_ms':int(time.time()*1000)+180000})
job=ResearchJob(research_id=run+'-visual-budget',request=ResearchRequest(query='Explicitly inspect the revenue chart trend without reading numerical values.',user_id=ctx.user_id,tenant_id=ctx.tenant_id,knowledge_sources=[SourceRef.model_validate(source)],resource_budget=ResourceBudget(vision_calls=1,image_pixels=4000000,output_tokens=700)))
configure(job);active_budget.set(job.research_id)
if 'submitted' not in state:
    result=ToolExecutor(ToolRegistryAdapter(ToolRegistry()),access_context=ctx).execute(tool_call_id='vision',tool_name='inspect_document_region',arguments=dict(document_id=did,question='Describe only the direction of the revenue chart trend. Do not provide numerical readings.',page=1,idempotency_key=run+'-visual-observation'),trace_id=run+'-visual')
    assert result.success,result.error_code
    mark('visual-not-original-evidence',not result.evidence and not result.structured_evidence)
    state['submitted']=result.data;save()
state['observation']=await_observation(state['submitted']);state['usage']=usage(job);save()
v=state['observation'];mark('real-vision-completed-as-review-only',v.get('review_status')=='needs_review' and not v['citation_authority'] and not v['observation']['extracted_values'])
mark('vision-ceilings-reserved-before-submit',state['usage']['used']['vision_calls']==1 and state['usage']['used']['image_pixels']==4000000 and state['usage']['used']['output_tokens']==700)
print(json.dumps({'checks':len(checks),'passed':all(c['passed'] for c in checks)}))
