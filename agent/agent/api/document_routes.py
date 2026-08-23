import asyncio

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from agent.authz.context import current_access_context
from agent.authz.store import permission_store
from agent.service.document_ingestion import ingest_uploaded_document

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    visibility: str = Form("users"),
    subject_ids: str = Form(""),
):
    if visibility not in {"all", "users", "departments"}:
        raise HTTPException(status_code=400, detail="invalid visibility")
    context = current_access_context.get()
    subjects = [item.strip() for item in subject_ids.split(",") if item.strip()]
    is_admin = "admin" in context.roles or "*" in context.permissions
    if visibility == "users" and not subjects:
        subjects = [context.user_id]
    if not is_admin and visibility == "users" and set(subjects) != {context.user_id}:
        raise HTTPException(status_code=403, detail="users may only assign uploads to themselves")
    if not is_admin and visibility == "departments":
        department = permission_store.user_department(context.user_id)
        if not department or set(subjects or [department]) != {department}:
            raise HTTPException(status_code=403, detail="users may only assign uploads to their department")
        subjects = [department]
    content = await file.read()
    if not content or len(content) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="file must be between 1 byte and 25 MB")
    try:
        return await asyncio.to_thread(
            ingest_uploaded_document,
            content,
            file.filename or "document",
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            visibility=visibility,
            subject_ids=subjects,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
