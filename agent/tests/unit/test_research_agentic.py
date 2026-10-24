import json

from agent.evidence.store import EvidenceStore
from agent.research.application import ResearchApplication
from agent.research.planner import ResearchPlanner
from agent.research.schemas import ResearchRequest, TaskStatus


def test_english_fallback_discloses_extract_and_keeps_evidence(monkeypatch):
    monkeypatch.setenv('RESEARCH_LLM_REPORT_ENABLED','false')
    app=ResearchApplication(evidence_store=EvidenceStore())
    job=app.create(ResearchRequest(query='Explain the FINOS CDM purpose',require_approval=False))
    task=job.plan.tasks[0];task.question='What is CDM?'
    job.plan.tasks=[task]
    item=app.evidence_store.create(job.research_id,task.task_id,'doc://finos','CDM is a machine-executable financial trade blueprint.')
    task.evidence_ids=[item.evidence_id];job.evidence_ids=[item.evidence_id]
    result=app._write_report(job)
    assert 'Model synthesis was unavailable' in result
    assert f'[Evidence {item.evidence_id}]' in result and 'doc://finos' in result
    import re
    assert not re.search(r'[\u4e00-\u9fff]',result)


def test_english_report_without_evidence_markers_is_rejected(monkeypatch):
    import pytest
    app=ResearchApplication(evidence_store=EvidenceStore())
    job=app.create(ResearchRequest(query='Explain the FINOS CDM purpose',require_approval=False))
    task=job.plan.tasks[0]
    item=app.evidence_store.create(job.research_id,task.task_id,'doc://finos','Financial trade blueprint.')
    task.evidence_ids=[item.evidence_id];job.evidence_ids=[item.evidence_id]
    monkeypatch.setattr('agent.llm.llm_client.LLMClient.chat',lambda self,messages,**kwargs:{'content':'# Report\n## Findings\n'+('Unsupported text. '*50)})
    with pytest.raises(ValueError,match='citation'):
        app._write_report_with_llm(job)


def test_llm_planner_builds_bounded_executable_dag(monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_PLANNING_ENABLED", "true")
    payload = {
        "title": "LCR 与 NSFR 对比研究",
        "sections": ["执行摘要", "对比分析", "风险与局限"],
        "max_parallel_tasks": 9,
        "tasks": [
            {"question": "检索两份报告", "purpose": "获取材料", "dependencies": [], "source_scope": ["local", "unapproved"], "planned_tools": ["search_documents", "unknown_tool"], "expected_output": "文档清单", "verification_steps": ["核验来源"], "acceptance_criteria": ["两份材料"], "max_searches": 9},
            {"question": "读取指标表格", "purpose": "提取数据", "dependencies": ["task-1"], "source_scope": ["local"], "planned_tools": ["get_document", "search_tables"], "expected_output": "指标表", "verification_steps": ["核验单位"], "acceptance_criteria": ["口径完整"], "max_searches": 4},
            {"question": "比较并生成报告", "purpose": "形成结论", "dependencies": ["task-2", "future-task"], "source_scope": ["local"], "planned_tools": ["compare_evidence", "generate_report"], "expected_output": "报告", "verification_steps": ["核验引用"], "acceptance_criteria": ["可追溯"], "max_searches": 3},
        ],
    }
    monkeypatch.setattr("agent.research.planner.LLMClient.chat", lambda self, messages, **kwargs: {"content": json.dumps(payload, ensure_ascii=False)})
    plan = ResearchPlanner().create("r1", "比较 LCR 与 NSFR", ["local"])
    assert plan.report_spec.title == "LCR 与 NSFR 对比研究"
    assert plan.max_parallel_tasks == 4
    assert plan.max_total_searches <= 20
    assert plan.tasks[0].planned_tools == ["search_documents"]
    assert plan.tasks[0].source_scope == ["local"]
    assert plan.tasks[2].dependencies == ["task-2"]


def test_llm_report_uses_only_known_evidence_ids(monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_REPORT_ENABLED", "true")
    app = ResearchApplication(evidence_store=EvidenceStore())
    job = app.create(ResearchRequest(query="比较流动性指标", require_approval=False))
    task = job.plan.tasks[0]
    task.status = TaskStatus.SUCCEEDED
    evidence = app.evidence_store.create(job.research_id, task.task_id, "doc://liquidity", "LCR 为 157%")
    task.evidence_ids = [evidence.evidence_id]
    job.evidence_ids = [evidence.evidence_id]
    report = "# 流动性研究报告\n\n## 执行摘要\n\n" + ("根据材料，LCR 为 157%。" * 30) + f" [证据 {evidence.evidence_id}]\n\n## 风险与局限\n\n仅覆盖当前材料。"
    monkeypatch.setattr("agent.llm.llm_client.LLMClient.chat", lambda self, messages, **kwargs: {"content": report})
    generated = app._write_report(job)
    assert "## 执行摘要" in generated
    assert f"[证据 {evidence.evidence_id}]" in generated
