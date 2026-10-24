import asyncio
import os
import hashlib
import mimetypes
import base64
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response

from agent.authz.context import current_access_context
from agent.authz.store import permission_store
from agent.service.document_ingestion import ingest_uploaded_document

router = APIRouter(prefix="/documents", tags=["documents"])


def _is_admin() -> bool:
    context = current_access_context.get()
    return "admin" in context.roles or "*" in context.permissions


def _source_type(document: dict) -> str:
    metadata = document.get("metadata") or {}
    explicit = str(metadata.get("source_type") or "").strip().lower()
    if explicit:
        return explicit
    source_url = str(document.get("source_url") or document.get("address") or "").lower()
    if source_url.startswith("upload://"): return "upload"
    if "confluence" in source_url: return "confluence"
    if "feishu" in source_url or "lark" in source_url: return "feishu"
    return "local"


def _document_access(doc_id: str) -> tuple[dict, bool]:
    from storage.document_store import load_document

    context = current_access_context.get()
    admin = _is_admin()
    from agent.knowledge.runtime import enabled,catalog
    if enabled():
        with catalog().transaction() as cur:catalog().version(cur,context,doc_id)
    if not permission_store.can_access_document(
        context.user_id, context.tenant_id, doc_id, tenant_admin=admin
    ):
        raise HTTPException(status_code=404, detail="document not found")
    document = load_document(doc_id)
    if not document:
        raise HTTPException(status_code=404, detail="document not found")
    return document, admin


@router.get("")
def list_knowledge_documents(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    q: str = Query(default="", max_length=200),
    source_type: Literal["all", "local", "upload", "confluence", "feishu"] = "all",
    ownership: Literal["all", "mine"] = "all",
    cursor: str | None = None,
):
    """List tenant documents without ever exposing rows outside the caller's ACL."""
    from storage.document_store import load_document

    context = current_access_context.get()
    admin = _is_admin()
    registered = permission_store.tenant_documents(context.tenant_id)
    allowed = permission_store.allowed_doc_ids_fail_closed(context.user_id, context.tenant_id,tenant_admin=admin)
    visible_rows = [row for row in registered if row["doc_id"] in (allowed or set())]
    from agent.knowledge.runtime import enabled,catalog
    catalog_versions={};catalog_acl=[]
    if enabled():
        from agent.knowledge.models import SourceSelection
        approved={source['document_id'] for source in catalog().authorize(context,SourceSelection())}
        visible_rows=[]
        with catalog().transaction() as cur:
            for did in sorted(approved):
                try:doc,kb,version=catalog().version(cur,context,did)
                except HTTPException as exc:
                    if exc.status_code==404:continue
                    raise
                visible_rows.append({'doc_id':did,'tenant_id':context.tenant_id,'title':doc['title']})
                catalog_versions[did]=(kb,version)
            cur.execute('SELECT doc_id,subject_type,subject_id FROM knowledge_document_acl WHERE tenant_id=%s AND doc_id=ANY(%s)',(context.tenant_id,list(approved)))
            catalog_acl=cur.fetchall()
    acl_rows = permission_store.document_acl_entries(row["doc_id"] for row in visible_rows)
    acl_rows.extend(catalog_acl)
    acl_by_doc: dict[str, list[dict]] = {}
    for row in acl_rows:
        acl_by_doc.setdefault(row["doc_id"], []).append(row)
    department = permission_store.user_department(context.user_id, context.tenant_id)
    query = q.strip().casefold()
    items = []
    for row in visible_rows:
        document = load_document(row["doc_id"]) or {}
        version_info=catalog_versions.get(row['doc_id'])
        if version_info and version_info[1]['collection_name']!='doc_chunks':
            kb,version=version_info
            document={'title':row['title'],'source_url':f"/api/knowledge/documents/{row['doc_id']}/versions/{version['version_id']}/source",'metadata':{'source_type':'upload','uploaded_by':kb['owner_id'],'filename':version['filename']}}
        metadata = document.get("metadata") or {}
        kind = _source_type(document)
        uploaded_by = str(metadata.get("uploaded_by") or "")
        is_own_upload = kind == "upload" and uploaded_by == context.user_id
        if source_type != "all" and kind != source_type:
            continue
        if ownership == "mine" and not is_own_upload:
            continue
        title = str(document.get("title") or row.get("title") or row["doc_id"])
        filename = str(metadata.get("filename") or metadata.get("stored_source_filename") or "")
        if query and query not in " ".join((title, filename, row["doc_id"], kind)).casefold():
            continue
        entries = acl_by_doc.get(row["doc_id"], [])
        entry_types = {entry["subject_type"] for entry in entries}
        if "all" in entry_types:
            visibility = "all"
        elif entry_types == {"user"}:
            visibility = "users"
        elif entry_types == {"department"}:
            visibility = "departments"
        else:
            visibility = "mixed" if entry_types else "restricted"
        if admin:
            access_reason = "tenant_admin"
        elif is_own_upload:
            access_reason = "own_upload"
        elif any(entry["subject_type"] == "user" and entry["subject_id"] == context.user_id for entry in entries):
            access_reason = "user_acl"
        elif any(entry["subject_type"] == "department" and entry["subject_id"] == (department or "") for entry in entries):
            access_reason = "department_acl"
        else:
            access_reason = "all_users"
        items.append({
            "doc_id": row["doc_id"],
            "title": title,
            "filename": filename,
            "source_type": kind,
            "source_url": str(document.get("source_url") or document.get("address") or ""),
            "chunk_count": version_info[1]['chunk_count'] if version_info else len(document.get("chunks") or []),
            "block_count": len(document.get("content_blocks") or []),
            "uploaded_by": uploaded_by if admin or is_own_upload else "",
            "is_own_upload": is_own_upload,
            "visibility": visibility,
            "access_reason": access_reason,
            "can_open_source": bool(version_info) or _resolve_source_path(row["doc_id"], document) is not None,
            "acl_entries": entries if admin else [],
        })
    items.sort(key=lambda item: (not item["is_own_upload"], item["title"].casefold(), item["doc_id"]))
    total = len(items)
    start = (page - 1) * page_size
    if cursor:
        try:
            marker = base64.urlsafe_b64decode(cursor.encode() + b"=" * (-len(cursor) % 4)).decode()
            start = next((index + 1 for index, item in enumerate(items) if item["doc_id"] == marker), len(items))
        except Exception as exc:
            raise HTTPException(status_code=400, detail="invalid cursor") from exc
    page_items = items[start:start + page_size]
    next_cursor = None
    if start + page_size < total and page_items:
        next_cursor = base64.urlsafe_b64encode(page_items[-1]["doc_id"].encode()).decode().rstrip("=")
    return {
        "items": page_items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "next_cursor": next_cursor,
        "has_more": bool(next_cursor),
        "is_admin": admin,
        "user_id": context.user_id,
    }


@router.get("/{doc_id}")
def view_document(doc_id: str):
    from agent.knowledge.runtime import enabled
    if enabled():
        from agent.api.knowledge_routes import document
        result=document(doc_id)
        return {**result,'doc_id':doc_id,'source_url':f"/api/knowledge/documents/{doc_id}/versions/{result['source']['document_version_id']}/source",'metadata':{},'content_truncated':len(result['content'])>=200000}
    document, _admin = _document_access(doc_id)
    content = str(document.get("content") or "")
    return {
        "doc_id": doc_id,
        "title": str(document.get("title") or doc_id),
        "content": content[:200_000],
        "content_truncated": len(content) > 200_000,
        "source_url": str(document.get("source_url") or document.get("address") or ""),
        "metadata": document.get("metadata") or {},
    }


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
    from agent.knowledge.runtime import enabled,catalog
    if enabled():
        from agent.api.knowledge_routes import source
        with catalog().transaction() as cur:_,_,version=catalog().version(cur,current_access_context.get(),doc_id)
        return source(doc_id,version['version_id'])
    document, _admin = _document_access(doc_id)
    source_path = _resolve_source_path(doc_id, document)
    if source_path is None and os.getenv("DATABASE_URL", ""):
        from agent.service.document_lifecycle import DocumentLifecycleService
        from storage.object_store import get_object_store
        context = current_access_context.get()
        row = DocumentLifecycleService(os.environ["DATABASE_URL"], get_object_store()).get_document(context.tenant_id, doc_id)
        if row and row.get("object_key"):
            content = get_object_store().get_bytes(row["object_key"])
            return Response(
                content=content,
                media_type=row.get("mime_type") or "application/octet-stream",
                headers={"Content-Disposition": f'inline; filename="{Path(row.get("filename") or doc_id).name}"', "X-Content-Type-Options": "nosniff"},
            )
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
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    from agent.knowledge.runtime import enabled
    if enabled():
        raise HTTPException(409,'use_explicit_knowledge_library_upload')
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
        department = permission_store.user_department(context.user_id, context.tenant_id)
        if not department or set(subjects or [department]) != {department}:
            raise HTTPException(status_code=403, detail="users may only assign uploads to their department")
        subjects = [department]
    content = await file.read()
    if not content or len(content) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="file must be between 1 byte and 25 MB")
    database_url = os.getenv("DATABASE_URL", "").strip()
    if database_url and os.getenv("DOCUMENT_INGESTION_MODE", "async").lower() == "async":
        try:
            from agent.service.document_lifecycle import DocumentLifecycleService
            from storage.object_store import get_object_store
            stable_key = idempotency_key or hashlib.sha256(
                context.tenant_id.encode() + context.user_id.encode() + content
            ).hexdigest()
            registered = await asyncio.to_thread(
                DocumentLifecycleService(database_url, get_object_store()).register_upload,
                content, file.filename or "document", tenant_id=context.tenant_id,
                user_id=context.user_id, visibility=visibility, subject_ids=subjects,
                idempotency_key=stable_key,
            )
            return {"doc_id": registered.doc_id, "version": registered.version,
                    "job_id": registered.job_id, "status": registered.status,
                    "processing": "asynchronous"}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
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
