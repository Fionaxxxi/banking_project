import json
import logging
import os

from agent.llm.llm_client import LLMClient
from .schemas import ResearchPlan, ResearchTask, ReportSpec


logger = logging.getLogger(__name__)
ALLOWED_RESEARCH_TOOLS = {
    "search_documents", "get_document", "search_tables", "calculate",
    "compare_evidence", "web_research", "generate_report",
    "wiki_search", "wiki_read_page", "wiki_read_sources", "wiki_search_evidence",
    "query_table_cells", "calculate_from_evidence", "inspect_document_region",
}


class ResearchPlanner:
    def create(self, research_id: str, query: str, source_scope: list[str], guidance: str = "") -> ResearchPlan:
        objective = query.strip()
        revision = guidance.strip()
        scopes = list(dict.fromkeys(source_scope or ["local"]))
        if os.getenv("RESEARCH_LLM_PLANNING_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}:
            try:
                return self._create_with_llm(research_id, objective, scopes, revision)
            except Exception as exc:
                logger.warning("[RESEARCH_PLAN] mode=deterministic_fallback error=%s", exc.__class__.__name__)
        retrieval_tools = ["search_documents", "get_document"]
        if any(scope.lower() in {"web", "internet", "web_research"} for scope in scopes):
            retrieval_tools.append("web_research")
        explicit_parts = [part.strip() for part in objective.replace("；", ";").split(";") if part.strip()]
        if len(explicit_parts) > 1:
            tasks = [ResearchTask(task_id=f"task-{index + 1}", question=part, purpose=f"检索并回答用户明确指定的研究子问题{f'；同时落实修改要求：{revision}' if revision else ''}", dependencies=[] if index == 0 else [f"task-{index}"], source_scope=scopes, planned_tools=retrieval_tools, expected_output="带引用的子问题结论", verification_steps=["检查结论与引用逐项对应"] + ([f"核对是否落实用户修改要求：{revision}"] if revision else []), acceptance_criteria=["至少一个可追溯证据"], max_searches=3) for index, part in enumerate(explicit_parts[:6])]
            return ResearchPlan(research_id=research_id, objective=objective, report_spec=ReportSpec(title=objective[:40] or "研究报告"), tasks=tasks, source_scope=scopes, max_total_searches=sum(task.max_searches for task in tasks), max_parallel_tasks=2)
        tasks = [
            ResearchTask(task_id="task-1", question=f"围绕“{objective}”检索企业知识库、用户附件及已批准在线知识源，建立候选文档清单。", purpose="确定研究范围并召回覆盖主题各方面的权威材料", source_scope=scopes, planned_tools=retrieval_tools, expected_output="候选文档与关键章节清单，包含来源、页码和相关性", verification_steps=["剔除无权限或低相关文档", "确认每个关键概念至少有一个可追溯来源"], acceptance_criteria=["至少召回两个独立证据片段", "所有证据包含文档标识或来源地址"], max_searches=3),
            ResearchTask(task_id="task-2", question=f"从已召回材料中提取与“{objective}”相关的定义、指标、表格、时间口径和关键事实。", purpose="把长文档与表格转换为可比较的结构化证据", dependencies=["task-1"], source_scope=scopes, planned_tools=["get_document", "search_tables", "calculate"], expected_output="结构化事实表，保留指标、数值、单位、期间和证据定位", verification_steps=["核对表头、单位和报告期", "计算结果必须能回溯到原始数值"], acceptance_criteria=["数值类事实包含单位和时间口径", "表格内容保留原始页码或单元格范围"], max_searches=3),
            ResearchTask(task_id="task-3", question=f"按统一维度分析和对比“{objective}”中的主体、指标、观点或方案，识别一致点与差异。", purpose="形成对称、可解释的比较结论", dependencies=["task-2"], source_scope=scopes, planned_tools=["compare_evidence", "calculate"], expected_output="对比矩阵及差异说明；适合时生成 Markdown 表格", verification_steps=["比较双方使用相同维度", "缺失值明确标记，不用推测补齐"], acceptance_criteria=["每项主要差异均绑定证据", "冲突数据同时保留并说明口径"], max_searches=2),
            ResearchTask(task_id="task-4", question="执行证据覆盖、来源独立性、数值一致性与引用定位检查，并对缺口发起补充检索。", purpose="在生成结论前建立证据门禁，降低遗漏与幻觉", dependencies=["task-1", "task-2", "task-3"], source_scope=scopes, planned_tools=["search_documents", "get_document", "compare_evidence"], expected_output="证据检查清单、冲突项、缺失项及补检建议", verification_steps=["逐项检查关键结论是否有证据", "交叉核验冲突数值和来源时间", "确认引用可打开并定位原文"], acceptance_criteria=["关键结论证据覆盖率达到计划要求", "未解决冲突和缺口明确披露"], max_searches=2),
            ResearchTask(task_id="task-5", question="基于通过检查的证据生成研究报告，包含结论、比较表、风险提示、证据引用和局限性。", purpose="将研究过程整理为可审批、可导出的交付物", dependencies=["task-4"], source_scope=scopes, planned_tools=["generate_report"], expected_output="带引用的 Markdown 研究报告草稿", verification_steps=["引用编号与证据逐一对应", "报告不得引入未检索到的新事实", "最终导出前进入人工审批"], acceptance_criteria=["结论、表格与风险说明完整", "所有关键事实可追溯", "报告标记证据局限"], max_searches=1),
        ]
        if revision:
            tasks[0].purpose += f"；用户要求：{revision}"
            tasks[0].verification_steps.append(f"确认后续任务完整落实修改要求：{revision}")
            tasks[-1].acceptance_criteria.append(f"最终报告明确回应用户修改要求：{revision}")
        return ResearchPlan(research_id=research_id, objective=objective, report_spec=ReportSpec(title=objective[:40] or "研究报告", sections=["执行摘要", "关键事实", "对比分析", "风险与局限", "证据来源"]), tasks=tasks, source_scope=scopes, max_total_searches=sum(task.max_searches for task in tasks), max_parallel_tasks=2)

    @staticmethod
    def _create_with_llm(research_id: str, objective: str, scopes: list[str], guidance: str) -> ResearchPlan:
        prompt = {
            "objective": objective,
            "approved_sources": scopes,
            "revision_guidance": guidance,
            "available_tools": sorted(ALLOWED_RESEARCH_TOOLS),
        }
        messages = [
            {"role": "system", "content": (
                "你是金融企业 Deep Research 规划器。只返回 JSON，不要 Markdown。"
                "把目标拆成 3-7 个有依赖关系、能真实执行的研究任务。任务必须覆盖：按批准范围检索知识库/附件/在线源、"
                "必要时读取原文和检索表格、比较或计算、证据覆盖与冲突检查、最后生成正式报告。"
                "不要调用未提供的工具，不得扩大 approved_sources。每个任务包含 question、purpose、dependencies、"
                "source_scope、planned_tools、expected_output、verification_steps、acceptance_criteria、max_searches。"
                "dependencies 只能引用前面的 task-N。顶层包含 title、sections、max_parallel_tasks；总检索预算不得超过 20。"
            )},
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
        ]
        model = os.getenv("RESEARCH_MODEL", "").strip() or None
        response = LLMClient(model=model).chat(messages, max_tokens=3000, temperature=0.1)
        text = str(response.get("content") or "").strip()
        if text.startswith("```"):
            text = "\n".join(text.splitlines()[1:-1]).strip()
        payload = json.loads(text)
        raw_tasks = payload.get("tasks") or []
        tasks = []
        for index, raw in enumerate(raw_tasks[:7], 1):
            task_id = f"task-{index}"
            prior_ids = {f"task-{number}" for number in range(1, index)}
            tools = [name for name in raw.get("planned_tools", []) if name in ALLOWED_RESEARCH_TOOLS]
            tasks.append(ResearchTask(
                task_id=task_id,
                question=str(raw.get("question") or "").strip(),
                purpose=str(raw.get("purpose") or "").strip(),
                dependencies=[dep for dep in raw.get("dependencies", []) if dep in prior_ids],
                source_scope=[scope for scope in raw.get("source_scope", scopes) if scope in scopes] or scopes,
                planned_tools=tools or ["search_documents"],
                expected_output=str(raw.get("expected_output") or "带引用的研究结论").strip(),
                verification_steps=[str(item).strip() for item in raw.get("verification_steps", []) if str(item).strip()][:6],
                acceptance_criteria=[str(item).strip() for item in raw.get("acceptance_criteria", []) if str(item).strip()][:6],
                max_searches=max(1, min(int(raw.get("max_searches", 3)), 6)),
            ))
        if len(tasks) < 3 or any(not task.question for task in tasks):
            raise ValueError("invalid_llm_research_plan")
        total = min(sum(task.max_searches for task in tasks), 20)
        while sum(task.max_searches for task in tasks) > total:
            candidate = next((task for task in reversed(tasks) if task.max_searches > 1), None)
            if candidate is None:
                break
            candidate.max_searches -= 1
        sections = [str(item).strip() for item in payload.get("sections", []) if str(item).strip()][:8]
        return ResearchPlan(
            research_id=research_id,
            objective=objective,
            report_spec=ReportSpec(title=str(payload.get("title") or objective[:40] or "研究报告"), sections=sections or ["执行摘要", "关键发现", "对比分析", "风险与局限", "证据来源"]),
            tasks=tasks,
            source_scope=scopes,
            max_total_searches=sum(task.max_searches for task in tasks),
            max_parallel_tasks=max(1, min(int(payload.get("max_parallel_tasks", 2)), 4)),
        )


class PlanValidator:
    def validate(self, plan: ResearchPlan) -> list[str]:
        ids = {task.task_id for task in plan.tasks}
        errors: list[str] = []
        if not plan.tasks: errors.append("empty_plan")
        if len(ids) != len(plan.tasks): errors.append("duplicate_task_id")
        for task in plan.tasks:
            if task.task_id in task.dependencies or any(dep not in ids for dep in task.dependencies): errors.append(f"invalid_dependency:{task.task_id}")
        visiting: set[str] = set(); visited: set[str] = set()
        graph = {task.task_id: task.dependencies for task in plan.tasks}
        def visit(node: str) -> None:
            if node in visiting: errors.append("dependency_cycle"); return
            if node in visited: return
            visiting.add(node)
            for dep in graph.get(node, []): visit(dep)
            visiting.remove(node); visited.add(node)
        for node in graph: visit(node)
        return sorted(set(errors))
