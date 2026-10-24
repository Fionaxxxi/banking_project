import pytest
from agent.research.application import ResearchApplication
from agent.research.schemas import ResearchRequest,ResearchApprovalDecision,ApprovalStage,ResearchStatus


def draft(monkeypatch):
    monkeypatch.setenv('RESEARCH_LLM_PLANNING_ENABLED','false')
    monkeypatch.setenv('KNOWLEDGE_RESEARCH_V5_ENABLED','true')
    app=ResearchApplication();job=app.create(ResearchRequest(query='Research liquidity'))
    job.approval_stage=ApprovalStage.FINAL_REPORT;job.approval_request_id='current-approval';job.report_version=3
    app.store.save(job)
    return app,job


def test_report_revision_is_queued_without_calling_a_model(monkeypatch):
    app,job=draft(monkeypatch)
    def forbidden(*args):raise AssertionError('model called outside approved execution context')
    monkeypatch.setattr(app,'_write_report',forbidden)
    revised=app.decide(job.research_id,ResearchApprovalDecision(decision='revise',expected_version=job.plan.version,
        expected_report_version=3,expected_approval_request_id='current-approval',section_feedback={'finding':'Remove unsupported judgment'}),actor_user_id='owner')
    assert revised.status==ResearchStatus.READY and revised.execution_phase=='synthesis'


def test_old_report_and_old_approval_cannot_approve_current_draft(monkeypatch):
    app,job=draft(monkeypatch)
    for version,request_id in [(2,'current-approval'),(3,'old-approval')]:
        with pytest.raises(ValueError,match='report_approval_version_conflict'):
            app.decide(job.research_id,ResearchApprovalDecision(decision='approve',expected_version=job.plan.version,
                expected_report_version=version,expected_approval_request_id=request_id),actor_user_id='owner')


def test_source_bound_plan_approves_only_safe_calculation_path(monkeypatch):
    from types import SimpleNamespace
    from agent.research.schemas import ResearchPlan,ResearchTask
    monkeypatch.setenv('KNOWLEDGE_RESEARCH_V5_ENABLED','true')
    plan=ResearchPlan(research_id='r',objective='Calculate revenue growth',tasks=[ResearchTask(task_id='t',question='Calculate growth',planned_tools=['calculate'])])
    ResearchApplication._bound_plan(plan,SimpleNamespace(knowledge_sources=[object()]))
    assert 'calculate' not in plan.tasks[0].planned_tools
    assert set(plan.tasks[0].planned_tools)=={'query_table_cells','calculate_from_evidence','search_documents'}


def test_plan_cannot_expand_unbounded_tool_work(monkeypatch):
    from types import SimpleNamespace
    from agent.research.schemas import ResearchPlan,ResearchTask
    monkeypatch.setenv('KNOWLEDGE_RESEARCH_V5_ENABLED','true')
    plan=ResearchPlan(research_id='r',objective='Research',tasks=[ResearchTask(task_id='t',question='Research',max_searches=9)])
    with pytest.raises(ValueError,match='resource_ceiling'):
        ResearchApplication._bound_plan(plan,SimpleNamespace(knowledge_sources=[object()]))
