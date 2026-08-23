from .schemas import ResearchPlan, ResearchTask, ReportSpec


class ResearchPlanner:
    def create(self, research_id: str, query: str, source_scope: list[str]) -> ResearchPlan:
        parts = [part.strip() for part in query.replace("；", ";").split(";") if part.strip()]
        if not parts:
            parts = [query.strip()]
        tasks = [ResearchTask(task_id=f"task-{index+1}", question=part, purpose="回答研究目标", acceptance_criteria=["至少一个可追溯证据"]) for index, part in enumerate(parts[:6])]
        return ResearchPlan(research_id=research_id, objective=query, report_spec=ReportSpec(title=query[:40] or "研究报告"), tasks=tasks, source_scope=source_scope)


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
