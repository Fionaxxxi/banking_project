"""Fail-closed, transactionally reserved execution ceilings (not billing usage)."""
from contextvars import ContextVar
from pydantic import BaseModel, ConfigDict, Field


class ResourceBudget(BaseModel):
    model_config = ConfigDict(extra='forbid')
    searches: int = Field(default=24, ge=0, le=100)
    ocr_pages: int = Field(default=0, ge=0, le=100)
    vision_calls: int = Field(default=0, ge=0, le=20)
    image_pixels: int = Field(default=0, ge=0, le=100_000_000)
    output_tokens: int = Field(default=64000, ge=0, le=500000)
    input_tokens: int = Field(default=250000, ge=0, le=2000000)


class BudgetExceeded(RuntimeError):
    def __init__(self, resource, requested):
        self.resource, self.requested = resource, requested
        super().__init__('research_budget_approval_required:' + resource)


active_budget = ContextVar('research_resource_budget', default=None)


def configure(job):
    from psycopg.types.json import Jsonb
    from agent.knowledge.runtime import catalog
    from agent.authz.context import current_access_context
    ctx = current_access_context.get()
    with catalog().transaction() as db:
        db.execute('''INSERT INTO knowledge_research_limits(tenant_id,research_id,approved)
            VALUES(%s,%s,%s) ON CONFLICT(tenant_id,research_id) DO UPDATE SET approved=EXCLUDED.approved''',
            (ctx.tenant_id, job.research_id, Jsonb(job.request.resource_budget.model_dump())))


def reserve(**costs):
    active = active_budget.get()
    if active is None:
        return
    from psycopg.types.json import Jsonb
    from agent.knowledge.runtime import catalog, check
    from agent.authz.context import current_access_context
    check()
    ctx = current_access_context.get()
    with catalog().transaction() as db:
        row = db.execute('''SELECT approved,used FROM knowledge_research_limits
            WHERE tenant_id=%s AND research_id=%s FOR UPDATE''', (ctx.tenant_id, active)).fetchone()
        if row is None:
            raise RuntimeError('research_budget_missing')
        used = dict(row['used'])
        for name, cost in costs.items():
            if name not in ResourceBudget.model_fields or not isinstance(cost, int) or cost < 0:
                raise ValueError('invalid_resource_reservation')
            requested = used.get(name, 0) + cost
            if requested > row['approved'].get(name, 0):
                raise BudgetExceeded(name, requested)
            used[name] = requested
        db.execute('UPDATE knowledge_research_limits SET used=%s WHERE tenant_id=%s AND research_id=%s',
                   (Jsonb(used), ctx.tenant_id, active))


def tool_reservation(name, arguments):
    if active_budget.get() is None:
        return
    # Research only consumes source-bound tools. Arbitrary arithmetic and web
    # observations cannot become source-backed report evidence.
    allowed = {'search_documents','get_document','search_tables',
               'wiki_search','wiki_read_page','wiki_read_sources','wiki_search_evidence',
               'query_table_cells','calculate_from_evidence','inspect_document_region'}
    if name not in allowed:
        raise ValueError('research_tool_not_approved:' + name)
    if name in {'search_documents','search_tables','wiki_search_evidence'}:
        reserve(searches=1)
    if name == 'inspect_document_region':
        # M3 renderer enforces a 4M-pixel output ceiling. Reserve the ceiling,
        # including failed/queued calls, independently of provider billing.
        reserve(vision_calls=1,image_pixels=4_000_000,output_tokens=700)


def usage(job):
    from agent.knowledge.runtime import catalog
    with catalog().transaction() as db:
        row = db.execute('SELECT approved,used FROM knowledge_research_limits WHERE tenant_id=%s AND research_id=%s',
                         (job.request.tenant_id, job.research_id)).fetchone()
    return row or {'approved': {}, 'used': {}}
