from .schemas import ResearchPlan, ResearchTask, TaskStatus


class DagScheduler:
    def ready_tasks(self, plan: ResearchPlan) -> list[ResearchTask]:
        done = {task.task_id for task in plan.tasks if task.status == TaskStatus.SUCCEEDED}
        return [task for task in plan.tasks if task.status in {TaskStatus.PENDING, TaskStatus.READY} and set(task.dependencies).issubset(done)]

    def validate(self, plan: ResearchPlan) -> None:
        ids = {task.task_id for task in plan.tasks}
        if any(dep not in ids for task in plan.tasks for dep in task.dependencies):
            raise ValueError("task dependency does not exist")
