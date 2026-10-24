"""Retire the nine previously installed Chinese sources, preserving recoverable backups."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
for folder in ("agent", "data-persistence", "data-pipeline", "toolset"):
    sys.path.insert(0, str(ROOT / folder))


def main():
    from storage.document_store import DOCS_DIR
    from storage.milvus_store import MilvusStore
    from retrieval.bm25_index import BM25Index
    import psycopg
    from psycopg.rows import dict_row
    from pymilvus import Collection
    base = ROOT / "datasets/finance_en_v1"
    base.mkdir(parents=True, exist_ok=True)
    report_path = base / "chinese_retirement.json"
    if report_path.exists():
        print("Chinese retirement already recorded; skipping", flush=True)
        return
    docs_root = Path(DOCS_DIR).resolve()
    if docs_root != (ROOT / "data-persistence/data/documents").resolve():
        raise ValueError("unexpected document root")
    files = sorted(docs_root.glob("zh-v1-*.json"))
    if len(files) != 9:
        raise ValueError(f"expected nine Chinese sources, found {len(files)}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup = base / "backups" / stamp
    backup.mkdir(parents=True)
    shutil.copytree(docs_root, backup / "documents_before_retirement")
    bm25_path = Path(BM25Index.default_index_path())
    shutil.copy2(bm25_path, backup / "bm25_index.pkl")
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        snapshot = {table:conn.execute(f"SELECT * FROM {table}").fetchall() for table in ("documents", "document_acl")}
        (backup / "document_metadata.json").write_text(json.dumps(snapshot, ensure_ascii=False, default=str), encoding="utf-8")
    store = MilvusStore()
    archive_name = "retired_chinese_" + stamp
    archive = store.init_collection(archive_name, dim=512)
    active = Collection("doc_chunks")
    ids = []
    vector_count = 0
    for file in files:
        if file.resolve().parent != docs_root:
            raise ValueError("document path escaped intended target")
        doc = json.loads(file.read_text(encoding="utf-8"))
        doc_id = doc["doc_id"]
        if doc_id != file.stem or not doc_id.startswith("zh-v1-"):
            raise ValueError("unexpected document identity")
        count = len(doc["chunks"])
        rows = active.query(f'doc_id == "{doc_id}"', output_fields=["embedding","chunk_id","chunk_text","doc_id","chunk_index","source_url"], limit=count+1, consistency_level="Strong")
        if len(rows) != count:
            raise ValueError("Chinese vector backup count mismatch")
        for offset in range(0, count, 256):
            batch = rows[offset:offset+256]
            archive.insert([[r[k] for r in batch] for k in ("embedding","chunk_id","chunk_text","doc_id","chunk_index","source_url")])
        ids.append(doc_id)
        vector_count += count
    archive.flush()
    store.delete_by_doc_ids(ids)
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute("UPDATE documents SET deleted_at=NOW(),status='deleted',updated_at=NOW() WHERE tenant_id='default' AND doc_id=ANY(%s)", (ids,))
        conn.execute("DELETE FROM document_acl WHERE tenant_id='default' AND doc_id=ANY(%s)", (ids,))
    for file in files:
        file.unlink()
    # Replace generated Chinese catalogue labels on retained English reports.
    for file in docs_root.glob("fb-v1-*.json"):
        doc = json.loads(file.read_text(encoding="utf-8"))
        doc["title"] = doc["metadata"]["financebench_doc_name"]
        doc["metadata"].update(language="en", question_answer_language="en")
        file.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            conn.execute("UPDATE documents SET title=%s,updated_at=NOW() WHERE tenant_id='default' AND doc_id=%s", (doc["title"], doc["doc_id"]))
    bm25 = BM25Index()
    bm25.build_from_documents()
    staged = bm25_path.with_suffix(".english.tmp")
    bm25.save(str(staged))
    staged.replace(bm25_path)
    report = dict(status="retired", removed_documents=9, removed_doc_ids=ids, archived_vectors=vector_count,
        vector_archive=archive_name, backup=backup.relative_to(ROOT).as_posix(),
        retained_documents=len(list(docs_root.glob("*.json"))), bm25_chunks=bm25.chunk_count,
        note="Original source folders are preserved offline; English-model rebuild follows separately")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
