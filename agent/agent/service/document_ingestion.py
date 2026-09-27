from __future__ import annotations

import os
import tempfile
import json
from pathlib import Path
from uuid import uuid4


def ingest_uploaded_document(content: bytes, filename: str, *, tenant_id: str, user_id: str, visibility: str, subject_ids: list[str]) -> dict:
    from parsers.registry import parse_file, supported_extensions
    from pipeline.chunker import chunk_from_blocks, chunk_text
    from pipeline.embedder import embed_texts
    from retrieval.bm25_index import BM25Index
    from storage.document_store import DOCS_DIR, save_document
    from storage.milvus_store import MilvusStore
    from agent.authz.store import permission_store

    extension = Path(filename).suffix.lower()
    if extension not in supported_extensions():
        raise ValueError(f"unsupported file type: {extension}")
    doc_id = f"upload-{uuid4().hex}"
    with tempfile.TemporaryDirectory(prefix="bank-agent-upload-") as directory:
        path = Path(directory) / f"document{extension}"
        path.write_bytes(content)
        parsed = parse_file(str(path))
        doc = parsed[0] if isinstance(parsed, list) else parsed
    doc.doc_id = doc_id
    doc.title = Path(filename).stem
    doc.address = f"upload://{tenant_id}/{doc_id}/{filename}"
    doc.source_url = doc.address
    doc.access_resource_id = doc_id
    doc.metadata.update({"source_type": "upload", "filename": filename, "tenant_id": tenant_id, "uploaded_by": user_id})
    doc.chunks = chunk_from_blocks(doc.content_blocks, doc_id, chunk_size=500, overlap=100) if doc.content_blocks else chunk_text(doc.content, doc_id, chunk_size=500, overlap=100)
    if not doc.chunks:
        raise ValueError("document has no extractable content")
    texts = [chunk.text for chunk in doc.chunks]
    vectors = embed_texts(texts)
    safe_filename = Path(filename).name or f"document{extension}"
    source_path = Path(DOCS_DIR).parent / "raws" / "uploads" / doc_id / safe_filename
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_bytes(content)
    doc.metadata["stored_source_filename"] = safe_filename
    save_document(doc_id, doc.model_dump(mode="json"))
    store = MilvusStore(host=os.getenv("MILVUS_HOST", "localhost"), port=os.getenv("MILVUS_PORT", "19530"))
    store.insert_chunks(vectors, [c.chunk_id for c in doc.chunks], texts, [doc_id] * len(texts), [c.index for c in doc.chunks], [doc.source_url] * len(texts))
    bm25 = BM25Index(); bm25.build_from_documents(); bm25.save(BM25Index.default_index_path())
    permission_store.set_document_acl(doc_id, tenant_id, doc.title, visibility, subject_ids)
    return {"doc_id": doc_id, "title": doc.title, "chunk_count": len(doc.chunks), "visibility": visibility, "subject_ids": subject_ids, "source_url": doc.source_url}


def process_registered_document(*, doc_id: str, version: int, content: bytes, filename: str,
                                tenant_id: str, user_id: str, database_url: str) -> dict:
    """Parse and index an upload already registered by DocumentLifecycleService."""
    import psycopg
    from parsers.registry import parse_file, supported_extensions
    from pipeline.chunker import chunk_from_blocks, chunk_text
    from pipeline.embedder import embed_texts
    from retrieval.bm25_index import BM25Index
    from storage.document_store import save_document
    from storage.milvus_store import MilvusStore

    extension = Path(filename).suffix.lower()
    if extension not in supported_extensions():
        raise ValueError(f"unsupported file type: {extension}")
    with psycopg.connect(database_url) as conn, conn.cursor() as cur:
        cur.execute("UPDATE documents SET status='validating',updated_at=NOW() WHERE tenant_id=%s AND doc_id=%s", (tenant_id, doc_id))
        cur.execute("UPDATE document_versions SET status='validating',updated_at=NOW() WHERE tenant_id=%s AND doc_id=%s AND version=%s", (tenant_id, doc_id, version))
    with tempfile.TemporaryDirectory(prefix="bank-agent-ingestion-") as directory:
        path = Path(directory) / f"document{extension}"
        path.write_bytes(content)
        parsed = parse_file(str(path))
        doc = parsed[0] if isinstance(parsed, list) else parsed
    doc.doc_id = doc_id
    doc.title = Path(filename).stem
    doc.address = f"upload://{tenant_id}/{doc_id}/{filename}"
    doc.source_url = doc.address
    doc.access_resource_id = doc_id
    doc.metadata.update({"source_type": "upload", "filename": filename, "tenant_id": tenant_id,
                         "uploaded_by": user_id, "document_version": version})
    doc.chunks = chunk_from_blocks(doc.content_blocks, doc_id, chunk_size=500, overlap=100) if doc.content_blocks else chunk_text(doc.content, doc_id, chunk_size=500, overlap=100)
    if not doc.chunks:
        raise ValueError("document has no extractable content")
    with psycopg.connect(database_url) as conn, conn.cursor() as cur:
        cur.execute("UPDATE documents SET status='indexing',updated_at=NOW() WHERE tenant_id=%s AND doc_id=%s", (tenant_id, doc_id))
        cur.execute("UPDATE document_versions SET status='indexing',updated_at=NOW() WHERE tenant_id=%s AND doc_id=%s AND version=%s", (tenant_id, doc_id, version))
    texts = [chunk.text for chunk in doc.chunks]
    vectors = embed_texts(texts)
    save_document(doc_id, doc.model_dump(mode="json"))
    vector_store = MilvusStore(host=os.getenv("MILVUS_HOST", "localhost"), port=os.getenv("MILVUS_PORT", "19530"))
    vector_store.insert_chunks(vectors, [c.chunk_id for c in doc.chunks], texts, [doc_id] * len(texts), [c.index for c in doc.chunks], [doc.source_url] * len(texts))
    bm25 = BM25Index(); bm25.build_from_documents(); bm25.save(BM25Index.default_index_path())
    index_version = f"{doc_id}:v{version}"
    with psycopg.connect(database_url) as conn, conn.cursor() as cur:
        cur.execute("""UPDATE document_versions SET status='active',chunk_count=%s,block_count=%s,
            index_version=%s,updated_at=NOW() WHERE tenant_id=%s AND doc_id=%s AND version=%s""",
            (len(doc.chunks), len(doc.content_blocks or []), index_version, tenant_id, doc_id, version))
        cur.execute("""UPDATE documents SET status='active',active_version=%s,updated_at=NOW()
            WHERE tenant_id=%s AND doc_id=%s""", (version, tenant_id, doc_id))
    return {"doc_id": doc_id, "version": version, "title": doc.title,
            "chunk_count": len(doc.chunks), "block_count": len(doc.content_blocks or []),
            "index_version": index_version}
