from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from agent.authz import permission_store
from agent.authz.context import current_access_context

router = APIRouter(prefix="/admin", tags=["admin"])

def require_admin():
    context = current_access_context.get()
    if "admin" not in context.roles and "admin" not in context.permissions and "*" not in context.permissions:
        raise HTTPException(status_code=403, detail="admin permission required")

class UserIn(BaseModel): user_id: str; name: str; department_id: str | None = None; active: bool = True
class DepartmentIn(BaseModel): department_id: str; name: str; parent_id: str | None = None
class DocumentAclIn(BaseModel): doc_id: str; tenant_id: str = "default"; title: str = ""; visibility: str = Field(pattern="^(all|users|departments)$"); subject_ids: list[str] = []

@router.get("/users")
def users(): require_admin(); return permission_store.users()
@router.post("/users")
def create_user(body: UserIn): require_admin(); permission_store.upsert_user(**body.model_dump()); return {"status":"ok","user_id":body.user_id}
@router.get("/departments")
def departments(): require_admin(); return permission_store.departments()
@router.post("/departments")
def create_department(body: DepartmentIn): require_admin(); permission_store.upsert_department(**body.model_dump()); return {"status":"ok","department_id":body.department_id}
@router.post("/documents/acl")
def configure_document_acl(body: DocumentAclIn): require_admin(); permission_store.set_document_acl(**body.model_dump()); return {"status":"ok","doc_id":body.doc_id}
