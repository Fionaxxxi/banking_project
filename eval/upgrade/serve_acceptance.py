"""Real, isolated persistent API for browser and frozen performance acceptance."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import time

from live_agent_baseline import configure, seed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen-plus")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--embedding", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    if os.getenv("M0_ISOLATED_RUNNER") != "1" or not Path("/workspace/data-persistence/data").is_mount():
        raise RuntimeError("requires isolated tmpfs acceptance runner")
    args.output.mkdir(parents=True, exist_ok=False)
    work = Path(tempfile.mkdtemp(prefix="m0-browser-"))
    os.chdir(work)
    config = configure(root, work, args.model, args.config, args.embedding)
    from usage_trace import install
    install(args.output / "model_calls.jsonl")
    os.environ.update({"RETRIEVAL_BACKEND": "hybrid", "DEFAULT_RETRIEVAL_MODE": "hybrid",
                      "MILVUS_HOST": "vectors", "MILVUS_PORT": "19530"})
    seed(root)
    from agent.authz.store import permission_store
    from storage.document_store import DOCS_DIR
    from storage.milvus_store import MilvusStore
    from pipeline.embedder import embed_texts
    # Only the public synthetic E corpus is opened to the test tenant. Browser
    # uploads retain the normal owner-bound default ACL.
    for doc in Path(DOCS_DIR).glob("m0-*.json"):
        data = json.loads(doc.read_text(encoding="utf-8"))
        permission_store.set_document_acl(data["doc_id"], "m0-tenant", data["title"], "all", [])
    store = MilvusStore(host="vectors", port="19530")
    for attempt in range(40):
        try:
            store.connect()
            break
        except Exception:
            if attempt == 39:
                raise
            time.sleep(1)
    rows = []
    for doc in Path(DOCS_DIR).glob("m0-*.json"):
        data = json.loads(doc.read_text(encoding="utf-8"))
        rows.extend((data["doc_id"], c, data["source_url"]) for c in data["chunks"])
    embeddings = embed_texts([c["text"] for _, c, _ in rows])
    store.insert_chunks(embeddings, [c["chunk_id"] for _, c, _ in rows], [c["text"] for _, c, _ in rows],
        [d for d, _, _ in rows], [c["index"] for _, c, _ in rows], [u for _, _, u in rows])
    config.update(RETRIEVAL_BACKEND="hybrid", DEFAULT_RETRIEVAL_MODE="hybrid", MILVUS_HOST="vectors", MILVUS_PORT="19530",
                  retrieval_backend="hybrid", milvus="isolated vectors:19530", embedding_dimension=len(embeddings[0]),
                  bff="source-built web on loopback 3301/3302", corpus="synthetic E plus owner-only browser uploads")
    (args.output / "runtime.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
