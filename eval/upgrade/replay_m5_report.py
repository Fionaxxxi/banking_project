"""Revalidate the already-paid real model output after the Markdown gate fix.

This does not substitute a fake model, fabricate content, or perform retrieval.
The immutable acceptance copy retains the rejected draft and original output.
"""
import json,sys,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
for folder in ('agent','data-persistence','toolset','data-pipeline'):sys.path.insert(0,str(ROOT/folder))
from agent.research.application import get_research_application
from agent.research.claims import verify
from agent.research.schemas import ApprovalStage,ResearchStatus
from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.knowledge.runtime import catalog
out=ROOT/'datasets/m5_acceptance';path=out/'research.json';state=json.loads(path.read_text(encoding='utf-8'))
target=state['mixed'] if '--mixed' in sys.argv else state
app=get_research_application();job=app._required(target['created']['research_id'])
ctx=AccessContext(user_id=job.request.user_id,tenant_id=job.request.tenant_id,roles=set(job.request.requester_roles))
current_access_context.set(ctx);catalog().validate_sources(ctx,[s.model_dump() for s in job.request.knowledge_sources])
assert job.status==ResearchStatus.AWAITING_APPROVAL and job.approval_stage==ApprovalStage.FINAL_REPORT
attempt=job.report_attempts[-1];saved=target['draft']['report_attempts'][-1]
assert attempt==saved and attempt['model']=='qwen3.7-max'
report=app._validate_report(attempt['content'],True,set(job.evidence_ids))
target.setdefault('verification_attempts',[]).append(job.model_dump(mode='json'))
job.draft_report=report;job.report_version+=1
job.claim_verification=verify(report,app.list_evidence(job))
app._request_approval(job,ApprovalStage.FINAL_REPORT);app.store.save(job)
target['draft']=job.model_dump(mode='json')
target['replay']={'model_output_sha256':hashlib.sha256(report.encode()).hexdigest(),'provider_calls':0,
    'reason':'The provider returned valid Markdown with level-one section headings; the old gate incorrectly required level-two headings. Revalidated the unchanged stored output with the corrected gate.'}
path.write_text(json.dumps(state,indent=2),encoding='utf-8')
print(json.dumps({'claims':len(job.claim_verification),'structural_failures':[c for c in job.claim_verification if c['structural_status']!='passed']}))
