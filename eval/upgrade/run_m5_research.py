"""Frozen private/mixed scope, real worker/model, resumable stage checkpoints."""
import json,time,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
exec(compile((ROOT/'eval/upgrade/run_m1_live_storage.py').read_text(encoding='utf-8').split('\ntry:\n',1)[0],'m5-research-http','exec'))
out=ROOT/'datasets/m5_acceptance';fixtures=json.loads((out/'live.json').read_text(encoding='utf-8'));run=fixtures['run_id']
p=out/'research.json';state=json.loads(p.read_text(encoding='utf-8')) if p.exists() else {'checks':[]}
checks=state['checks']
def save():p.write_text(json.dumps(state,indent=2,default=str),encoding='utf-8')
def mark(n,ok):checks.append(dict(name=n,passed=bool(ok)));save();assert ok,n
def wait_stage(rid):
    for _ in range(360):
        job=expect('read-research',call('alice','/research/jobs/'+rid),200)
        state['latest']=job;save()
        if job['status'] in {'awaiting_approval','completed','failed','cancelled'}:return job
        time.sleep(1)
    raise TimeoutError(rid)
def prepare():
    selection=dict(mode='personal_only',personal_knowledge_base_ids=[fixtures['scopes']['personal']['kb']])
    if 'created' not in state:
        state['created']=expect('create-private-research',call('alice','/research/jobs',dict(query='What revenue and net income did Meridian Bank report in 2025?',source_selection=selection,require_approval=False)),200);save()
    job=state['created'];rid=job['research_id']
    mark('private-forces-three-approvals',job['request']['require_approval'] and job['request']['require_evidence_approval'] and job['request']['require_report_approval'] and job['status']=='awaiting_approval')
    expect('private-admin-cannot-read',call('admin','/research/jobs/'+rid,admin=True),404)
    expect('private-admin-cannot-approve',call('admin','/research/jobs/'+rid+'/approve',{},admin=True),404)
    expect('private-peer-cannot-approve',call('bob','/research/jobs/'+rid+'/approve',{}),404)
    if 'patched' not in state:
        task=job['plan']['tasks'][0];task.update(question='What revenue and net income did Meridian Bank report in 2025?',planned_tools=['search_documents'],dependencies=[],max_searches=1)
        state['patched']=expect('bounded-plan-patch',call('alice','/research/jobs/'+rid+'/plan',dict(expected_version=job['plan']['version'],tasks=[task],max_total_searches=1,max_parallel_tasks=1),method='PATCH'),200);save()
    current=expect('read-current',call('alice','/research/jobs/'+rid),200)
    if current['approval_stage']=='plan':
        state['started_at']=time.time();save()
        expect('owner-plan-approval',call('alice','/research/jobs/'+rid+'/approve',{}),200)
    job=wait_stage(rid)
    mark('real-worker-evidence-review',job['status']=='awaiting_approval' and job['approval_stage']=='evidence_review' and bool(job['evidence_ids']))
    state['evidence_review']=job;save()
def synthesize():
    rid=state['created']['research_id'];current=expect('before-evidence-approval',call('alice','/research/jobs/'+rid),200)
    if current['approval_stage']=='evidence_review':expect('owner-evidence-approval',call('alice','/research/jobs/'+rid+'/approve',{}),200)
    job=wait_stage(rid);state['draft']=job;save()
    mark('real-report-final-approval',job['status']=='awaiting_approval' and job['approval_stage']=='final_report' and bool(job['draft_report']))
    mark('frozen-private-sources',job['request']['knowledge_sources']==state['created']['request']['knowledge_sources'])
    mark('precall-reservations-recorded',job['resource_usage']['used'].get('searches',0)>0 and job['resource_usage']['used'].get('output_tokens',0)>0)
    expect('unapproved-export-denied',call('alice','/research/jobs/'+rid+'/export?format=markdown'),409)
def retry():
    rid=state['created']['research_id'];job=expect('read-before-retry',call('alice','/research/jobs/'+rid),200)
    state.setdefault('failed_attempts',[]).append(job);save()
    expect('rerun-failed-task',call('alice','/research/jobs/'+rid+'/approval/decisions',dict(decision='revise',expected_version=job['plan']['version'],rerun_task_ids=[job['plan']['tasks'][0]['task_id']],comment='Retry retrieval after configuring the worker object store.')),200)
    job=wait_stage(rid);state['evidence_review']=job;save()
    mark('retry-real-worker-evidence-review',job['approval_stage']=='evidence_review' and bool(job['evidence_ids']))
def regenerate():
    rid=state['created']['research_id'];job=expect('read-before-report-retry',call('alice','/research/jobs/'+rid),200)
    state.setdefault('report_retries',[]).append(job);save()
    expect('regenerate-report-only',call('alice','/research/jobs/'+rid+'/approval/decisions',dict(decision='revise',expected_version=job['plan']['version'],section_feedback={'report':'Answer the revenue and net income question in English with exact original citations. Do not invent additional financial metrics.'},comment='Preserve evidence and regenerate report with sufficient output budget.')),200)
    job=wait_stage(rid);state['draft']=job;save()
    mark('regenerated-report-awaits-review',job['status']=='awaiting_approval' and job['approval_stage']=='final_report')
def finish():
    import hashlib
    rid=state['created']['research_id'];job=expect('read-final-draft',call('alice','/research/jobs/'+rid),200)
    review=json.loads((out/'research_semantic_review.json').read_text(encoding='utf-8'))
    assert review['passed'] and review['report_sha256']==hashlib.sha256(job['draft_report'].encode()).hexdigest() and review['report_version']==job['report_version']
    mark('real-report-semantic-source-reviewed',bool(job['report_attempts']) and all(c['structural_status']=='passed' for c in job['claim_verification']))
    body=dict(decision='approve',expected_version=job['plan']['version'],expected_report_version=job['report_version'],expected_approval_request_id=job['approval_request_id'],comment=review['rationale'],idempotency_key='m5-reviewed-final')
    expect('old-report-version-denied',call('alice','/research/jobs/'+rid+'/approval/decisions',dict(body,expected_report_version=job['report_version']-1)),409)
    expect('old-approval-request-denied',call('alice','/research/jobs/'+rid+'/approval/decisions',dict(body,expected_approval_request_id='old-request')),409)
    expect('unversioned-final-approval-denied',call('alice','/research/jobs/'+rid+'/approve',{}),409)
    completed=expect('owner-versioned-final-approval',call('alice','/research/jobs/'+rid+'/approval/decisions',body),200)
    mark('approved-real-report-completed',completed['status']=='completed' and completed['report']==job['draft_report'] and all(c['semantic_status']=='reviewed_by_approver' for c in completed['claim_verification']))
    expect('private-idempotency-admin-denied',call('admin','/research/jobs/'+rid+'/approval/decisions',body,admin=True),404)
    exported=expect('approved-private-export',call('alice','/research/jobs/'+rid+'/export?format=markdown'),200)
    (out/'private-report.md').write_bytes(exported)
    expect('private-export-peer-denied',call('bob','/research/jobs/'+rid+'/export?format=markdown'),404)
    state['completed']=completed;save()
def mixed_prepare():
    m=state.setdefault('mixed',{});personal=dict(mode='personal_only',personal_knowledge_base_ids=[fixtures['scopes']['personal']['kb']])
    if 'created' not in m:
        m['created']=expect('create-budget-gated-research',call('alice','/research/jobs',dict(query='What revenue and net income did Meridian Bank report in 2025?',source_selection=personal,resource_budget=dict(output_tokens=0))),200);save()
    rid=m['created']['research_id'];job=expect('read-budget-gated',call('alice','/research/jobs/'+rid),200)
    if job['approval_stage']=='plan':
        task=job['plan']['tasks'][0];task.update(question='What revenue and net income did Meridian Bank report in 2025?',planned_tools=['search_documents'],dependencies=[],max_searches=1)
        expect('mixed-bounded-plan',call('alice','/research/jobs/'+rid+'/plan',dict(expected_version=job['plan']['version'],tasks=[task],max_total_searches=1,max_parallel_tasks=1),method='PATCH'),200)
        expect('start-zero-token-budget',call('alice','/research/jobs/'+rid+'/approve',{}),200)
        job=wait_stage(rid)
    mark('budget-exhaustion-pauses-before-provider',job['approval_stage']=='scope_change' and job['resource_usage'].get('used',{}).get('output_tokens',0)==0 and job['pending_resource_budget']['output_tokens']>0)
    m['paused']=job;save()
    selection=dict(mode='mixed',enterprise_knowledge_base_ids=[fixtures['scopes']['enterprise']['kb']],personal_knowledge_base_ids=[fixtures['scopes']['personal']['kb']])
    proposed=expect('source-and-budget-proposal',call('alice','/research/jobs/'+rid+'/scope-proposal',dict(source_selection=selection,resource_budget=dict(output_tokens=64000),expected_version=job['plan']['version'])),200)
    mark('proposal-does-not-change-effective-manifest',len(proposed['request']['knowledge_sources'])==1 and len(proposed['pending_knowledge_sources'])==2 and proposed['request']['resource_budget']['output_tokens']==0)
    expect('mixed-expansion-admin-denied',call('admin','/research/jobs/'+rid+'/approve',{},admin=True),404)
    expect('owner-expansion-approval',call('alice','/research/jobs/'+rid+'/approve',{}),200)
    job=wait_stage(rid);m['evidence_review']=job;save()
    mark('approved-expansion-executes-mixed-only',len(job['request']['knowledge_sources'])==2 and job['request']['resource_budget']['output_tokens']==64000 and job['approval_stage']=='evidence_review' and bool(job['evidence_ids']))
def mixed_synthesize():
    m=state['mixed'];rid=m['created']['research_id'];job=expect('read-mixed-before-report',call('alice','/research/jobs/'+rid),200)
    if job['approval_stage']=='evidence_review':expect('mixed-evidence-approval',call('alice','/research/jobs/'+rid+'/approve',{}),200)
    job=wait_stage(rid);m['draft']=job;save()
    mark('mixed-report-awaits-owner',job['approval_stage']=='final_report' and bool(job['report_attempts']) and bool(job['claim_verification']))
def mixed_revise():
    m=state['mixed'];rid=m['created']['research_id'];job=expect('read-mixed-review',call('alice','/research/jobs/'+rid),200)
    m.setdefault('report_retries',[]).append(job);save()
    expect('mixed-semantic-revision',call('alice','/research/jobs/'+rid+'/approval/decisions',dict(decision='revise',expected_version=job['plan']['version'],expected_report_version=job['report_version'],expected_approval_request_id=job['approval_request_id'],section_feedback={'conclusion':'Remove the unsupported evaluative phrase robust capital and liquidity metrics. Report only the numeric observations; no strength, safety or regulatory assessment is supported by this testing fixture.'},comment='Semantic review: financial strength cannot be inferred from isolated ratios. Preserve all original evidence.')),200)
    job=wait_stage(rid);m['draft']=job;save()
    mark('mixed-semantic-revision-awaits-review',job['approval_stage']=='final_report')
def mixed_finish():
    import hashlib
    m=state['mixed'];rid=m['created']['research_id'];job=expect('read-mixed-final-draft',call('alice','/research/jobs/'+rid),200)
    review=json.loads((out/'mixed_semantic_review.json').read_text(encoding='utf-8'))
    assert review['passed'] and review['report_sha256']==hashlib.sha256(job['draft_report'].encode()).hexdigest() and review['report_version']==job['report_version']
    mark('mixed-real-report-claims-pass',all(c['structural_status']=='passed' for c in job['claim_verification']))
    body=dict(decision='approve',expected_version=job['plan']['version'],expected_report_version=job['report_version'],expected_approval_request_id=job['approval_request_id'],comment=review['rationale'],idempotency_key='m5-reviewed-mixed-final')
    expect('mixed-admin-final-denied',call('admin','/research/jobs/'+rid+'/approval/decisions',body,admin=True),404)
    completed=expect('mixed-owner-final-approval',call('alice','/research/jobs/'+rid+'/approval/decisions',body),200)
    mark('mixed-report-completed',completed['status']=='completed')
    exported=expect('mixed-owner-export',call('alice','/research/jobs/'+rid+'/export?format=markdown'),200);(out/'mixed-report.md').write_bytes(exported)
    m['completed']=completed;save()
if __name__=='__main__':
    try:globals()[sys.argv[1]]()
    finally:save()
