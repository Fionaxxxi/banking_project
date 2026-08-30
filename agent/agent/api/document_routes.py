import asyncio
import mimetypes
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from agent.authz.context import current_access_context
from agent.authz.store import permission_store
from agent.service.document_ingestion import ingest_uploaded_document

router = APIRouter(prefix="/documents", tags=["documents"])


def _resolve_source_path(doc_id: str, document: dict) -> Path | None:
    from storage.document_store import DOCS_DIR

    data_root = Path(DOCS_DIR).parent.resolve()
    metadata = document.get("metadata") or {}
    filename = Path(
        str(metadata.get("stored_source_filename") or metadata.get("filename") or "")
    ).name
    if filename:
        upload_path = (data_root / "raws" / "uploads" / doc_id / filename).resolve()
        if upload_path.is_file() and data_root in upload_path.parents:
            return upload_path

    repository_path = str(metadata.get("repository_path") or "").strip()
    if repository_path:
        project_root = Path(__file__).resolve().parents[3]
        candidate = (project_root / repository_path).resolve()
        if candidate.is_file() and project_root in candidate.parents:
            return candidate
    return None


@router.get("/{doc_id}/source")
def view_document_source(doc_id: str):
    from storage.document_store import load_document

    context = current_access_context.get()
    is_admin = "admin" in context.roles or "*" in context.permissions
    if not permission_store.can_access_document(
        context.user_id, context.tenant_id, doc_id, tenant_admin=is_admin
    ):
        raise HTTPException(status_code=404, detail="document not found")

    document = load_document(doc_id)
    if not document:
        raise HTTPException(status_code=404, detail="document not found")
    source_path = _resolve_source_path(doc_id, document)
    if source_path is None:
        raise HTTPException(status_code=404, detail="original source file is unavailable")

    media_type = mimetypes.guess_type(source_path.name)[0] or "application/octet-stream"
    return FileResponse(
        source_path,
        media_type=media_type,
        filename=source_path.name,
        content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff"},
    )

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
