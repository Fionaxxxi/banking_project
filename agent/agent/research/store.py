from __future__ import annotations
from copy import deepcopy
from .schemas import ResearchJob, ResearchEvent


class ResearchStore:
    def __init__(self):
        self.jobs: dict[str, ResearchJob] = {}
        self.events: dict[str, list[ResearchEvent]] = {}
        self.checkpoints: dict[str, ResearchJob] = {}

    def save(self, job: ResearchJob, *, outbox_event: str | None = None) -> ResearchJob:
        job.version += 1
        self.jobs[job.research_id] = deepcopy(job)
        return deepcopy(job)

    def get(self, research_id: str) -> ResearchJob | None:
        job = self.jobs.get(research_id)
        return deepcopy(job) if job else None

    def emit(self, event: ResearchEvent) -> None:
        self.events.setdefault(event.research_id, []).append(event)

    def list_events(self, research_id: str) -> list[ResearchEvent]:
        return list(self.events.get(research_id, []))

    def checkpoint(self, job: ResearchJob) -> str:
        checkpoint_id = f"{job.research_id}:v{job.version}"
        self.checkpoints[checkpoint_id] = deepcopy(job)
        return checkpoint_id

    def restore(self, checkpoint_id: str) -> ResearchJob | None:
        job = self.checkpoints.get(checkpoint_id)
        return deepcopy(job) if job else None

    def list_recoverable(self) -> list[ResearchJob]:
        return [deepcopy(job) for job in self.jobs.values() if job.status in {"ready", "researching"}]

    def list_jobs(self) -> list[ResearchJob]:
        return [deepcopy(job) for job in self.jobs.values()]
