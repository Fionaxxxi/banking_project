"""Build a staged Chinese index, back up active knowledge, then replace it locally.

Run inside the authorized local business Agent container. No chat/user tables are erased.
"""
import argparse
import hashlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
for name in ("data-pipeline", "data-persistence", "toolset", "agent"):
    sys.path.insert(0, str(ROOT / name))


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--replace-local-knowledge", action="store_true", required=True)
    p.add_argument("--resume-stage", default="")
    args = p.parse_args()
    dataset = ROOT / "datasets/finance_zh_v1"
    if (dataset / "installation_report.json").exists():
        raise RuntimeError("this corpus is already installed; do not repeat destructive replacement")
    prepared = dataset / "prepared"
    files = sorted(prepared.glob("zh-v1-*.json"))
    if len(files) < 7:
        raise ValueError("need at least seven successfully staged source documents")
    from pipeline.embedder import embed_texts
    from storage.milvus_store import MilvusStore
    from storage.document_store import DOCS_DIR
    from retrieval.bm25_index import BM25Index
    from agent.authz.store import permission_store
    from pymilvus import Collection, utility
    import psycopg
    from psycopg.rows import dict_row
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup = dataset / "backups" / stamp
    backup.mkdir(parents=True, exist_ok=False)
    data_root = Path(DOCS_DIR).parent.resolve()
    if data_root != (ROOT / "data-persistence/data").resolve():
        raise ValueError("unexpected data root")
    docs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    for doc in docs:
        source = (ROOT / doc["metadata"]["repository_path"]).resolve()
        if dataset.resolve() not in source.parents or not source.is_file():
            raise ValueError("source outside corpus")
        if hashlib.sha256(source.read_bytes()).hexdigest() != doc["metadata"]["source_sha256"]:
            raise ValueError("staged document does not match the original source hash")
        if not doc["chunks"] or doc["metadata"].get("language") != "zh":
            raise ValueError("invalid staged document")
    stage = args.resume_stage or "finance_zh_v1_stage_" + stamp
    if not stage.startswith("finance_zh_v1_stage_") or not stage.replace("_", "").isalnum():
        raise ValueError("invalid staging collection")
    store = MilvusStore()
    store.connect()
    rows = [(d, c) for d in docs for c in d["chunks"]]
    started = time.monotonic()
    if args.resume_stage:
        if not utility.has_collection(stage) or Collection(stage).num_entities != len(rows):
            raise ValueError("resume requires a fully populated staging collection")
        print(f"reusing complete stage: {stage}", flush=True)
    for offset in range(len(rows) if args.resume_stage else 0, len(rows), 64):
        batch = rows[offset:offset+64]
        vectors = embed_texts([c["text"] for _, c in batch])
        if len(vectors[0]) != 512:
            raise ValueError("expected Chinese BGE 512-dimensional embeddings")
        store.insert_chunks(vectors, [c["chunk_id"] for _, c in batch], [c["text"] for _, c in batch],
            [d["doc_id"] for d, _ in batch], [c["index"] for _, c in batch],
            [d["source_url"] for d, _ in batch], collection_name=stage)
        print(f"embedded {min(offset+64,len(rows))}/{len(rows)}", flush=True)
    Collection(stage).flush()
    if Collection(stage).num_entities != len(rows):
        raise RuntimeError("staged vector count mismatch")
    bm25 = BM25Index()
    for file in prepared.glob("*.json"):
        if not file.name.startswith("zh-v1-"):
            if file.name != "preparation_report.json":
                raise ValueError("unexpected non-document JSON in staging")
            shutil.move(str(file), str(dataset / file.name))
    bm25.build_from_documents(str(prepared))
    bm25.save(str(dataset / "staged_bm25.pkl"))
    # Back up before removing anything from the active corpus.
    shutil.copytree(Path(DOCS_DIR), backup / "documents")
    for name in ("bm25_index.pkl", "authz.sqlite3"):
        if (data_root / name).is_file():
            shutil.copy2(data_root / name, backup / name)
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        snapshot = {}
        for table in ("documents", "document_acl", "document_versions"):
            snapshot[table] = conn.execute(f"SELECT * FROM {table}").fetchall()
        dump(backup / "document_metadata.json", snapshot)
    old = "doc_chunks_archive_" + stamp
    had_old = utility.has_collection("doc_chunks")
    if had_old:
        utility.rename_collection("doc_chunks", old)
    try:
        utility.rename_collection(stage, "doc_chunks")
    except Exception:
        if had_old:
            utility.rename_collection(old, "doc_chunks")
        raise
    # Every deletion is a flat JSON file within the checked document directory.
    old_files = list(Path(DOCS_DIR).glob("*.json"))
    for file in old_files:
        if file.resolve().parent != Path(DOCS_DIR).resolve():
            raise ValueError("document deletion escaped target directory")
        file.unlink()
    for doc in docs:
        dump(Path(DOCS_DIR) / f"{doc['doc_id']}.json", doc)
    shutil.copy2(dataset / "staged_bm25.pkl", data_root / "bm25_index.pkl")
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute("UPDATE documents SET deleted_at=NOW(),status='deleted',updated_at=NOW() WHERE deleted_at IS NULL")
        conn.execute("DELETE FROM document_acl")
    for doc in docs:
        permission_store.set_document_acl(doc["doc_id"], "default", doc["title"], "all", [])
    queries = ["招商银行2024年营业收入", "中国银行2024年资本充足率", "香港金融服务业增加价值"]
    smoke = []
    for query in queries:
        lexical = bm25.search(query, top_k=5)
        vector = store.search_similar(embed_texts([query])[0], top_k=5)
        smoke.append(dict(query=query, bm25_doc_ids=[r["doc_id"] for r in lexical],
                          vector_doc_ids=[r.entity.get("doc_id") for r in vector]))
    report = dict(status="installed", corpus="finance_zh_v1", tenant="default", documents=len(docs),
        chunks=len(rows), old_json_files_removed=len(old_files), archive_collection=old if had_old else None,
        backup=str(backup.relative_to(ROOT)), embedding="bge-small-zh-v1.5", dimension=512,
        seconds=round(time.monotonic()-started, 2), smoke=smoke,
        note="资料入库及中文检索冒烟；M0 验收仍暂停；原始旧文件和历史评测集仅保留归档，不在活动索引中")
    dump(dataset / "installation_report.json", report)
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
