"""Append the previous 20 FinanceBench originals using the current parser and Chinese model.

Stage all documents first. Published questions, answers and evidence labels are never indexed.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
for directory in ("data-pipeline", "data-persistence", "toolset", "agent"):
    sys.path.insert(0, str(ROOT / directory))
BASE = ROOT / "datasets/financebench_v1"


def write(path, payload):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    temporary.replace(path)


def bound_duplicate_context(document):
    """Keep full document/blocks/chunk text; bound only duplicated parent context."""
    changed = 0
    for chunk in document["chunks"]:
        parent = chunk.get("parent_text", "")
        if len(parent) <= 8000:
            continue
        text = chunk["text"]
        position = parent.find(text)
        if position < 0 or len(text) > 8000:
            window = text
        else:
            start = max(0, position - 1500)
            if start + 8000 < position + len(text):
                start = position + len(text) - 8000
            window = parent[start:start+8000]
        chunk["parent_text"] = window
        changed += 1
    document["metadata"]["parent_context_profile"] = "anchored-window-8000-full-document-preserved"
    return changed


def main():
    from parsers.registry import parse_file
    from pipeline.chunker import chunk_from_blocks
    from pipeline.embedder import embed_texts
    from storage.milvus_store import MilvusStore
    from storage.document_store import DOCS_DIR
    from retrieval.bm25_index import BM25Index
    from agent.authz.store import permission_store
    from pymilvus import Collection
    import psycopg
    from psycopg.rows import dict_row
    manifest = json.loads((BASE / "manifest.json").read_text(encoding="utf-8"))
    rows = manifest["records"]
    if len(rows) != 20 or any(not r["id"].startswith("fb-v1-") for r in rows):
        raise ValueError("expected the frozen previous 20-document FinanceBench subset")
    prepared = BASE / "prepared"
    prepared.mkdir(exist_ok=True)
    state_path = BASE / "staging_progress.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"completed": {}}
    store = MilvusStore()
    collection = store.init_collection("financebench_v1_zh_stage", dim=512)
    for index, row in enumerate(rows, 1):
        source = (ROOT / row["path"]).resolve()
        if BASE.resolve() not in source.parents or hashlib.sha256(source.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("invalid source or source hash")
        doc_id = row["id"]
        target = prepared / f"{doc_id}.json"
        if doc_id in state["completed"]:
            if state["completed"][doc_id]["sha256"] != row["sha256"] or not target.exists():
                raise ValueError("stale checkpoint")
            document = json.loads(target.read_text(encoding="utf-8"))
            if bound_duplicate_context(document):
                write(target, document)
            print(f"[{index}/20] reuse {doc_id}", flush=True)
            continue
        print(f"[{index}/20] parse {row['doc_name']}", flush=True)
        if target.exists():
            document = json.loads(target.read_text(encoding="utf-8"))
            if document["metadata"]["source_sha256"] != row["sha256"]:
                raise ValueError("stale staged parse")
        else:
            parsed = parse_file(str(source))
            if isinstance(parsed, list):
                if len(parsed) != 1:
                    raise ValueError("expected one parsed document")
                parsed = parsed[0]
            parsed.doc_id = doc_id
            parsed.title = f"{row['company']} {row['period']} 财务报告（{row['doc_type']}）"
            parsed.source_url = row["source_url"]
            parsed.address = row["source_url"]
            parsed.access_resource_id = doc_id
            parsed.metadata.update(source_type="local", corpus_version="financebench_v1", language="en",
                question_answer_language="zh", repository_path=row["path"], source_sha256=row["sha256"],
                filename=source.name, financebench_doc_name=row["doc_name"], company=row["company"],
                period=row["period"], chunking_profile="block-aware-500-semantic-off")
            parsed.chunks = chunk_from_blocks(parsed.content_blocks, doc_id, chunk_size=500, overlap=100, semantic_embedder=False)
            if not parsed.chunks:
                raise ValueError("no extractable chunks")
            document = parsed.model_dump(mode="json")
        trimmed = bound_duplicate_context(document)
        write(target, document)
        print(f"[{index}/20] parsed {len(document['chunks'])} chunks; bounded {trimmed} duplicate contexts", flush=True)
        chunks = document["chunks"]
        collection.delete(f'doc_id == "{doc_id}"')
        for offset in range(0, len(chunks), 128):
            batch = chunks[offset:offset+128]
            vectors = embed_texts([c["text"] for c in batch])
            if len(vectors[0]) != 512:
                raise ValueError("Chinese model must emit 512 dimensions")
            collection.insert([vectors, [c["chunk_id"] for c in batch], [c["text"] for c in batch],
                [doc_id]*len(batch), [c["index"] for c in batch], [document["source_url"]]*len(batch)])
        collection.flush()
        state["completed"][doc_id] = dict(sha256=row["sha256"], chunks=len(chunks))
        write(state_path, state)
        print(f"[{index}/20] indexed {doc_id}: {len(chunks)} chunks", flush=True)
    # All source parsing and vector generation succeeded before publication.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup = BASE / "backups" / stamp
    backup.mkdir(parents=True)
    root = Path(DOCS_DIR).resolve()
    if root != (ROOT / "data-persistence/data/documents").resolve():
        raise ValueError("unexpected active document directory")
    shutil.copytree(root, backup / "documents")
    bm25_path = Path(BM25Index.default_index_path())
    shutil.copy2(bm25_path, backup / "bm25_index.pkl")
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        write(backup / "document_metadata.json", {table:conn.execute(f"SELECT * FROM {table}").fetchall() for table in ("documents", "document_acl")})
    active = Collection("doc_chunks")
    total = 0
    for row in rows:
        doc_id = row["id"]
        count = state["completed"][doc_id]["chunks"]
        vector_rows = collection.query(f'doc_id == "{doc_id}"', output_fields=["embedding","chunk_id","chunk_text","doc_id","chunk_index","source_url"], limit=count+1, consistency_level="Strong")
        if len(vector_rows) != count:
            raise ValueError(f"staging count mismatch: {doc_id}")
        active.delete(f'doc_id == "{doc_id}"')
        for offset in range(0, count, 256):
            batch = vector_rows[offset:offset+256]
            active.insert([[r[k] for r in batch] for k in ("embedding","chunk_id","chunk_text","doc_id","chunk_index","source_url")])
        shutil.copy2(prepared / f"{doc_id}.json", root / f"{doc_id}.json")
        total += count
    active.flush()
    bm25 = BM25Index()
    bm25.build_from_documents()
    temp = bm25_path.with_suffix(".financebench.tmp")
    bm25.save(str(temp))
    temp.replace(bm25_path)
    for row in rows:
        doc = json.loads((prepared / f"{row['id']}.json").read_text(encoding="utf-8"))
        permission_store.set_document_acl(doc["doc_id"], "default", doc["title"], "all", [])
    report = dict(status="installed", added_documents=20, added_chunks=total,
        active_documents=len(list(root.glob("*.json"))), active_bm25_chunks=bm25.chunk_count,
        embedding="bge-small-zh-v1.5", dimension=512, question_answer_language="zh",
        originals_language="en", backup=backup.relative_to(ROOT).as_posix(),
        manifest_sha256=hashlib.sha256((BASE / "manifest.json").read_bytes()).hexdigest(),
        note="当前解析器形成的入库基线；不是完整多模态能力或M0验收通过")
    write(BASE / "installation_report.json", report)
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
