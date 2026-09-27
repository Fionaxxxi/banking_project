import asyncio

from agent.research.application import ResearchApplication
from agent.research.dispatcher import ResearchDispatcher
from agent.research.schemas import ResearchJob, ResearchRequest, ResearchStatus
from agent.research.store import ResearchStore
from agent.research.worker import ResearchWorker


class OutboxStore(ResearchStore):
    def __init__(self):
        super().__init__()
        self.outbox_events = []

    def save(self, job, *, outbox_event=None):
        if outbox_event:
            self.outbox_events.append((job.research_id, outbox_event))
        return super().save(job)


def test_distributed_start_writes_ready_outbox_without_local_task(monkeypatch):
    monkeypatch.setenv("RESEARCH_EXECUTION_MODE", "distributed")
    store = OutboxStore()
    app = ResearchApplication(store=store, lease_manager=False)
    job = app.create(ResearchRequest(query="LCR", require_approval=False))
    app.start(job.research_id)
    assert store.outbox_events == [(job.research_id, "research_job_ready")]
    assert app._tasks == {}


class FakeOutboxStore:
    def __init__(self):
        self.published = []
        self.released = []

    def claim_outbox(self, *_args):
        return [{"id": 7, "research_id": "r1", "event_type": "research_job_ready", "payload": {}, "attempts": 1}]

    def mark_outbox_published(self, record_id):
        self.published.append(record_id)

    def release_outbox(self, record_id):
        self.released.append(record_id)


class FakeQueue:
    def __init__(self):
        self.enqueued = []
        self.messages = []
        self.acked = []
        self.failed = []

    async def enqueue(self, research_id, **fields):
        self.enqueued.append((research_id, fields))

    async def heartbeat_worker(self, _worker_id):
        return None

    async def acquire(self, _consumer_id):
        return self.messages.pop(0) if self.messages else None

    async def ack(self, message_id):
        self.acked.append(message_id)

    async def retry_or_dead_letter(self, message_id, fields, error):
        self.failed.append((message_id, fields, error))
        return True


def test_dispatcher_delivers_and_marks_outbox():
    store, queue = FakeOutboxStore(), FakeQueue()
    delivered = asyncio.run(ResearchDispatcher(store, queue).dispatch_once())
    assert delivered == 1
    assert queue.enqueued == [("r1", {"outbox_id": 7})]
    assert store.published == [7]
    assert store.released == []


class FakeApplication:
    worker_id = "worker-test"

    def __init__(self, job, fail=False):
        self.store = self
        self.job = job
        self.fail = fail

    def get(self, _research_id):
        return self.job

    async def _run_with_lease(self, _research_id):
        if self.fail:
            raise RuntimeError("worker crashed")
        self.job.status = ResearchStatus.COMPLETED
        return self.job


def test_worker_acks_success_and_retries_unexpected_failure():
    job = ResearchJob(research_id="r1", request=ResearchRequest(query="LCR"), status=ResearchStatus.READY)
    queue = FakeQueue()
    queue.messages.append(("1-0", {"research_id": "r1", "attempt": "0"}))
    assert asyncio.run(ResearchWorker(FakeApplication(job), queue).process_once())
    assert queue.acked == ["1-0"]

    job.status = ResearchStatus.READY
    queue.messages.append(("2-0", {"research_id": "r1", "attempt": "0"}))
    assert asyncio.run(ResearchWorker(FakeApplication(job, fail=True), queue).process_once())
    assert queue.failed[0][0] == "2-0"
