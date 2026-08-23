from __future__ import annotations
import argparse, json, os, shutil, sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
for path in (ROOT / "data-pipeline", ROOT / "data-persistence", ROOT / "toolset"):
    sys.path.insert(0, str(path))

from models.document import Document
from pipeline.chunker import chunk_from_blocks, chunk_text
from pipeline.embedder import embed_texts
from retrieval.bm25_index import BM25Index
from storage.document_store import DOCS_DIR, save_document
from storage.milvus_store import MilvusStore


def main() -> int:
    parser = argparse.ArgumentParser(description="Rebuild semantic parent-child chunks and indexes")
    parser.add_argument("--skip-milvus", action="store_true")
    parser.add_argument("--strict-milvus", action="store_true")
    parser.add_argument("--chunk-size", type=int, default=700)
    parser.add_argument("--bm25-only", action="store_true")
    args = parser.parse_args()
    docs_dir = Path(DOCS_DIR)
    backup = ROOT / "deploy" / "index-backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
    backup.mkdir(parents=True, exist_ok=True)
    files = sorted(docs_dir.glob("*.json"))
    for file in files:
        shutil.copy2(file, backup / file.name)
    store = MilvusStore()
    rebuilt, vectorized, failures = 0, 0, []
    for file in ([] if args.bm25_only else files):
        try:
            document = Document.model_validate(json.loads(file.read_text(encoding="utf-8")))
            document.chunks = (
                chunk_from_blocks(document.content_blocks, document.doc_id, chunk_size=args.chunk_size, overlap=0)
                if document.content_blocks else chunk_text(document.content, document.doc_id, chunk_size=args.chunk_size, overlap=100)
            )
            save_document(document.doc_id, document.model_dump(mode="json")); rebuilt += 1
            if not args.skip_milvus and document.chunks:
                texts = [chunk.text for chunk in document.chunks]
                store.delete_by_doc_ids([document.doc_id])
                store.insert_chunks(embed_texts(texts), [c.chunk_id for c in document.chunks], texts, [document.doc_id] * len(texts), [c.index for c in document.chunks], [document.source_url] * len(texts))
                vectorized += 1
        except Exception as exc:
            failures.append({"file": file.name, "error": str(exc)})
            if args.strict_milvus:
                break
    bm25 = BM25Index(); bm25.build_from_documents(); bm25.save(BM25Index.default_index_path())
    report = {"documents":len(files),"rebuilt":rebuilt,"vectorized":vectorized,"skip_milvus":args.skip_milvus,"failures":failures,"backup":str(backup)}
    report_path = ROOT / "deploy" / "test-reports" / "hierarchical-index-rebuild-latest.json"
    report_path.parent.mkdir(parents=True, exist_ok=True); report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"Rebuilt: {rebuilt}/{len(files)}  Vectorized: {vectorized}  Failures: {len(failures)}")
    print(f"Backup: {backup}\nReport: {report_path}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
