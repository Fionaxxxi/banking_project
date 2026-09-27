from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from agent.authz import permission_store
from agent.authz.context import current_access_context
from agent.research import get_research_application
from agent.research.production import PostgresResearchStore, RedisResearchStreamQueue
from agent.jobs.store import PostgresJobStore
from agent.jobs.queue import RedisJobQueue
import os
import asyncio

router = APIRouter(prefix="/admin", tags=["admin"])

def require_admin():
    context = current_access_context.get()
    if "admin" not in context.roles and "admin" not in context.permissions and "*" not in context.permissions:
        raise HTTPException(status_code=403, detail="admin permission required")

class UserIn(BaseModel): user_id: str; name: str; department_id: str | None = None; active: bool = True
class DepartmentIn(BaseModel): department_id: str; name: str; parent_id: str | None = None
class DocumentAclIn(BaseModel): doc_id: str; tenant_id: str = "default"; title: str = ""; visibility: str = Field(pattern="^(all|users|departments)$"); subject_ids: list[str] = []
class ResearchApprovalPolicyIn(BaseModel):
    tenant_id: str = "default"; allow_creator_plan: bool = True; allow_creator_evidence: bool = True; allow_creator_final: bool = True
    require_distinct_final_approver: bool = False; timeout_seconds: int = Field(default=604800, ge=60, le=2592000); timeout_action: str = Field(default="wait", pattern="^(wait|cancel)$")
class ResearchApproverIn(BaseModel):
    tenant_id: str = "default"; department_id: str = "*"; user_id: str; stage: str = Field(pattern=r"^(plan|scope_change|evidence_review|final_report|\*)$"); enabled: bool = True

@router.get("/users")
def users(): require_admin(); return permission_store.users(current_access_context.get().tenant_id)
@router.post("/users")
def create_user(body: UserIn): require_admin(); permission_store.upsert_user(**body.model_dump(), tenant_id=current_access_context.get().tenant_id); return {"status":"ok","user_id":body.user_id}
@router.get("/departments")
def departments(): require_admin(); return permission_store.departments(current_access_context.get().tenant_id)
@router.post("/departments")
def create_department(body: DepartmentIn): require_admin(); permission_store.upsert_department(**body.model_dump(), tenant_id=current_access_context.get().tenant_id); return {"status":"ok","department_id":body.department_id}
@router.post("/documents/acl")
def configure_document_acl(body: DocumentAclIn):
    require_admin(); data=body.model_dump(); data["tenant_id"]=current_access_context.get().tenant_id
    permission_store.set_document_acl(**data); return {"status":"ok","doc_id":body.doc_id}
@router.get("/research-approval-policy")
def research_approval_policy(): require_admin(); return permission_store.research_approval_policy(current_access_context.get().tenant_id)
@router.post("/research-approval-policy")
def configure_research_approval_policy(body: ResearchApprovalPolicyIn): require_admin(); data=body.model_dump(); data.pop("tenant_id"); return permission_store.set_research_approval_policy(current_access_context.get().tenant_id, **data)
@router.get("/research-approvers")
def research_approvers(): require_admin(); return permission_store.research_approvers(current_access_context.get().tenant_id)
@router.post("/research-approvers")
def configure_research_approver(body: ResearchApproverIn): require_admin(); data=body.model_dump(); data["tenant_id"]=current_access_context.get().tenant_id; permission_store.set_research_approver(**data); return {"status":"ok"}

@router.get("/research/runtime")
async def research_runtime():
    require_admin()
    store = get_research_application().store
    database = await asyncio.to_thread(store.runtime_metrics) if isinstance(store, PostgresResearchStore) else {"backend": type(store).__name__}
    redis_url = os.getenv("REDIS_URL", "")
    queue = {}
    if redis_url:
        adapter = RedisResearchStreamQueue(redis_url)
        try:
            await adapter.ensure_group()
            queue = await adapter.runtime_metrics()
        finally:
            await adapter.redis.aclose()
    return {
        "database": database,
        "queue": queue,
        "policy": {
            "tenant_dispatch_quota": int(os.getenv("RESEARCH_TENANT_DISPATCH_QUOTA", "5")),
            "configured_workers": int(os.getenv("RESEARCH_CONFIGURED_WORKERS", "3")),
        },
    }


@router.get("/platform/runtime")
async def platform_runtime():
    require_admin()
    context = current_access_context.get()
    database_url = os.getenv("DATABASE_URL", "")
    redis_url = os.getenv("REDIS_URL", "")
    database = await asyncio.to_thread(PostgresJobStore(database_url).runtime_metrics, context.tenant_id) if database_url else {"backend": "unavailable"}
    queue = {}
    if redis_url:
        adapter = RedisJobQueue(redis_url)
        try:
            await adapter.ensure_group()
            queue = await adapter.runtime_metrics()
        finally:
            await adapter.redis.aclose()
    return {"database": database, "queue": queue, "configured_workers": int(os.getenv("PLATFORM_CONFIGURED_WORKERS", "2"))}
