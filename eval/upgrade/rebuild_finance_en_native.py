"""Rebuild the English-only corpus with a pinned local English embedding model."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
for folder in ("agent", "data-persistence", "data-pipeline", "toolset"):
    sys.path.insert(0, str(ROOT / folder))
BASE = ROOT / "datasets/finance_en_v1/repairs/native_preservation_v2"


def write(path, payload):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
    temp.replace(path)


def main():
    if (BASE / "installation_report.json").exists():
        print("English installation already recorded; skipping", flush=True)
        return
    from parsers.registry import parse_file
    from pipeline.chunker import chunk_from_blocks
    from pipeline.embedder import embed_texts
    from storage.document_store import DOCS_DIR
    from storage.milvus_store import MilvusStore
    from retrieval.bm25_index import BM25Index
    from agent.authz.store import permission_store
    from append_financebench import bound_duplicate_context
    from pymilvus import Collection, utility
    import psycopg
    from psycopg.rows import dict_row
    model = Path(os.environ["LOCAL_EMBEDDING_MODEL_PATH"])
    assets = json.loads((BASE / "model_assets.json").read_text(encoding="utf-8"))
    for name, expected in assets["files"].items():
        path = model / name
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"English model asset differs: {name}")
    manifest_path = BASE / "manifest.json"
    manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    records = json.loads(manifest_path.read_text(encoding="utf-8"))["records"]
    if len(records)!=29 or any(r["language"]!="en" for r in records):
        raise ValueError("expected 29 English sources")
    docs_root = Path(DOCS_DIR).resolve()
    if docs_root != (ROOT / "data-persistence/data/documents").resolve():
        raise ValueError("unexpected active document directory")
    prepared = BASE / "prepared"
    prepared.mkdir(exist_ok=True)
    if len(list(prepared.glob("*.json"))) != 29:
        raise ValueError("all 29 candidate documents must be prepared before indexing")
    state_path = BASE / "staging_progress.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else dict(manifest_sha256=manifest_hash, completed={})
    if state["manifest_sha256"] != manifest_hash:
        raise ValueError("input manifest changed during staging")
    store = MilvusStore()
    stage_name = "finance_en_native_v2_stage"
    stage = store.init_collection(stage_name, dim=384)
    for index, row in enumerate(records, 1):
        source = (ROOT / row["path"]).resolve()
        if ROOT not in source.parents or hashlib.sha256(source.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("source hash or location mismatch")
        doc_id = row["id"]
        target = prepared / f"{doc_id}.json"
        if doc_id in state["completed"]:
            print(f"[{index}/29] reuse {doc_id}", flush=True)
            continue
        print(f"[{index}/29] prepare {doc_id}", flush=True)
        if target.exists():
            doc = json.loads(target.read_text(encoding="utf-8"))
        elif doc_id.startswith("fb-v1-"):
            doc = json.loads((docs_root / f"{doc_id}.json").read_text(encoding="utf-8"))
        else:
            parsed = parse_file(str(source))
            if isinstance(parsed, list):
                if len(parsed)!=1:
                    raise ValueError("expected one source document")
                parsed = parsed[0]
            parsed.doc_id = doc_id
            parsed.title = row["title"]
            parsed.address = row["source_url"]
            parsed.source_url = row["source_url"]
            parsed.access_resource_id = doc_id
            if row["format"] == "xlsx":
                for block in parsed.content_blocks:
                    if block.text.startswith("工作表:"):
                        block.text = block.text.replace("工作表:", "Worksheet:", 1)
                parsed.content = "\n\n".join(b.to_markdown() for b in parsed.content_blocks if not b.is_empty)
            parsed.chunks = chunk_from_blocks(parsed.content_blocks, doc_id, chunk_size=500, overlap=100, semantic_embedder=False)
            if not parsed.chunks:
                raise ValueError("no extractable source text")
            doc = parsed.model_dump(mode="json")
        doc["title"] = row["title"]
        doc["metadata"].update(source_type="local", language="en", question_answer_language="en", corpus_version="finance_en_v1",
            repository_path=row["path"], filename=source.name, source_sha256=row["sha256"], source_format=row["format"],
            embedding_model="bge-small-en-v1.5", embedding_dimension=384, origin=row["origin"],
            scope=row.get("scope", "Original public financial document"))
        bound_duplicate_context(doc)
        write(target, doc)
        chunks = doc["chunks"]
        # Preserve document/chunk ordering; only group inference batches by
        # length to avoid padding every short passage to a long outlier.
        inference_chunks = sorted(chunks, key=lambda chunk: len(chunk["text"]), reverse=True)
        stage.delete(f'doc_id == "{doc_id}"')
        for offset in range(0,len(inference_chunks),128):
            batch = inference_chunks[offset:offset+128]
            vectors = embed_texts([c["text"] for c in batch])
            if len(vectors[0]) != 384:
                raise ValueError("expected 384-dimensional English vectors")
            stage.insert([vectors,[c["chunk_id"] for c in batch],[c["text"] for c in batch],
                [doc_id]*len(batch),[c["index"] for c in batch],[doc["source_url"]]*len(batch)])
        stage.flush()
        state["completed"][doc_id]=dict(chunks=len(chunks),sha256=row["sha256"])
        write(state_path,state)
        print(f"[{index}/29] indexed {doc_id}: {len(chunks)} chunks",flush=True)
    for row in records:
        doc_id=row["id"]
        count=state["completed"][doc_id]["chunks"]
        found=stage.query(f'doc_id == "{doc_id}"',output_fields=["chunk_id"],limit=count+1,consistency_level="Strong")
        if len(found)!=count:
            raise ValueError(f"staged count mismatch: {doc_id}")
    bm25=BM25Index()
    bm25.build_from_documents(str(prepared))
    bm25.save(str(BASE / "staged_bm25.pkl"))
    stamp=datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup=BASE / "backups" / ("english_switch_"+stamp)
    backup.mkdir(parents=True)
    shutil.copytree(docs_root,backup / "documents")
    index_path=Path(BM25Index.default_index_path())
    shutil.copy2(index_path,backup / "bm25_index.pkl")
    with psycopg.connect(os.environ["DATABASE_URL"],row_factory=dict_row) as conn:
        write(backup / "document_metadata.json",{table:conn.execute(f"SELECT * FROM {table}").fetchall() for table in ("documents","document_acl")})
    archive="english_transition_archive_"+stamp
    utility.rename_collection("doc_chunks",archive)
    try:
        utility.rename_collection(stage_name,"doc_chunks")
    except Exception:
        utility.rename_collection(archive,"doc_chunks")
        raise
    for row in records:
        doc_id=row["id"]
        shutil.copy2(prepared / f"{doc_id}.json",docs_root / f"{doc_id}.json")
        if doc_id.startswith("en-v1-"):
            permission_store.set_document_acl(doc_id,"default",row["title"],"all",[])
    shutil.copy2(BASE / "staged_bm25.pkl",index_path)
    report=dict(status="installed",language="en",question_answer_language="en",documents=len(records),
        retained_financebench_documents=20,new_documents=9,formats={f:sum(r["format"]==f for r in records) for f in ("pdf","docx","xlsx","md")},
        chunks=bm25.chunk_count,embedding_model="bge-small-en-v1.5",dimension=384,manifest_sha256=manifest_hash,
        backup=backup.relative_to(ROOT).as_posix(),previous_vector_archive=archive,
        note="Native-preservation candidate index; original baseline remains frozen; acceptance pending")
    write(BASE / "installation_report.json",report)
    print(json.dumps(report,ensure_ascii=False),flush=True)


if __name__ == "__main__":
    main()
