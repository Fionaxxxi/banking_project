"""Run current Agent over real loopback HTTP, real BM25 and configured LLM.

Designed for the reusable M0 runner with the source tree read-only and the data
directory on tmpfs. This is an explicit BM25/SQLite profile, not production parity.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time


def configure(root, work, model, config, embedding):
    from dotenv import dotenv_values
    values = dotenv_values(config)
    endpoint = values.get("LLM_API_BASE")
    key = values.get("LLM_API_KEY")
    if not endpoint or not endpoint.startswith("https://") or not key:
        raise ValueError("configured HTTPS model endpoint and key required")
    # Do not inherit production persistence, models or third-party API keys.
    for name in list(os.environ):
        if any(token in name for token in ("API_KEY", "DATABASE_URL", "REDIS_URL")):
            os.environ.pop(name)
    env = {
        "PYTHON_DOTENV_DISABLED": "1", "AUTH_MODE": "jwt",
        "JWT_SECRET": "m0-isolated-synthetic-only-secret-00000000000", "JWT_ISSUER": "m0", "JWT_AUDIENCE": "m0",
        "AUTHZ_STORE_BACKEND": "sqlite", "AUTHZ_DB_PATH": str(work / "authz.db"),
        "CHAT_STORE_BACKEND": "sqlite", "MEMORY_STORE_BACKEND": "sqlite",
        "RESEARCH_STORE_BACKEND": "sqlite", "RESEARCH_DB_PATH": str(work / "research.db"),
        "RESEARCH_EXECUTION_MODE": "local", "DOCUMENT_INGESTION_MODE": "sync",
        "RESEARCH_LLM_PLANNING_ENABLED": "false", "RESEARCH_LLM_REPORT_ENABLED": "false",
        "RETRIEVAL_BACKEND": "bm25", "DEFAULT_RETRIEVAL_MODE": "bm25",
        "RERANK_ENABLED": "false", "QUERY_REWRITE_ENABLED": "false",
        "QUERY_UNDERSTANDING_ENABLED": "false", "HYBRID_INTENT_ROUTER_ENABLED": "false",
        "UNIFIED_QUERY_UNDERSTANDING_ENABLED": "false", "CASCADED_QUERY_UNDERSTANDING_ENABLED": "false",
        "LLM_MODEL": model, "LLM_API_BASE": endpoint, "LLM_API_KEY": key,
        "QUERY_PREPARATION_MODEL": model, "ANSWER_COMPLETENESS_MODEL": model, "ANSWER_FAST_MODEL": model,
        "LLM_TEMPERATURE": "0", "LLM_MAX_TOKENS": "768", "LLM_TIMEOUT": "45", "LLM_MAX_RETRIES": "0",
        "MAX_AGENT_ITERATIONS": "3", "LLM_MAX_CONCURRENCY": "1",
        "LONG_TERM_MEMORY_ENABLED": "false", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
        "LOCAL_EMBEDDING_MODEL_PATH": str(embedding), "LOG_LEVEL": "WARNING",
    }
    os.environ.update(env)
    for folder in (root, root / "agent", root / "data-pipeline", root / "data-persistence", root / "toolset"):
        sys.path.insert(0, str(folder))
    return {k: v for k, v in env.items() if k not in {"LLM_API_KEY", "LLM_API_BASE", "JWT_SECRET"}}


def seed(root):
    import fitz
    from storage.document_store import DOCS_DIR, save_document
    from agent.authz.store import permission_store
    from retrieval.bm25_index import BM25Index
    source = (root / "evals/upgrade/fixtures/multimodal/native.pdf").read_bytes()
    with fitz.open(stream=source, filetype="pdf") as native:
        financial_text, appendix_text = native[0].get_text(), native[1].get_text()
    for doc_id, title, text in (
        ("m0-financial", "Synthetic Financial Report", financial_text),
        ("m0-distractor", "Synthetic Office Rules", "Office opening hours are 09:00 to 17:00. This document contains no financial figures."),
        ("m0-appendix", "Synthetic Appendix", appendix_text),
    ):
        directory = Path(DOCS_DIR).parent / "raws/uploads" / doc_id
        directory.mkdir(parents=True, exist_ok=True)
        filename = "source.txt" if doc_id == "m0-distractor" else "source.pdf"
        (directory / filename).write_bytes(text.encode() if filename.endswith(".txt") else source)
        save_document(doc_id, {"doc_id": doc_id, "title": title, "content": text,
            "source_url": f"upload://m0-tenant/{doc_id}/{filename}", "classification": "internal",
            "metadata": {"filename": filename, "stored_source_filename": filename, "tenant_id": "m0-tenant", "uploaded_by": "alice"},
            "chunks": [{"chunk_id": doc_id + "_chunk_0", "index": 0, "text": text}]})
        permission_store.set_document_acl(doc_id, "m0-tenant", title, "users", ["alice"])
    index = BM25Index()
    index.build_from_documents()
    index.save(BM25Index.default_index_path())


def run(args):
    import httpx
    import jwt
    import uvicorn
    root = Path(__file__).resolve().parents[2]
    # Refuse to write seed data into the caller's business checkout on the host.
    if os.getenv("M0_ISOLATED_RUNNER") != "1" or not Path("/workspace/data-persistence/data").is_mount():
        raise RuntimeError("requires explicitly isolated runner with tmpfs data mount")
    args.output.mkdir(parents=True, exist_ok=False)
    work = Path(tempfile.mkdtemp(prefix="m0-live-"))
    os.chdir(work)
    config = configure(root, work, args.model, args.config, args.embedding)
    seed(root)
    from app import app
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    results = []
    def record(case_id, condition, **observations):
        results.append({"case_id": case_id, "status": "pass" if condition else "fail", "layer": "L2", "kind": "live_agent_http", **observations})
    def headers(user="alice", tenant="m0-tenant"):
        token = jwt.encode({"sub": user, "tenant_id": tenant, "permissions": ["read", "search", "research"],
                            "roles": ["analyst"], "iss": "m0", "aud": "m0", "exp": int(time.time()) + 600},
                           "m0-isolated-synthetic-only-secret-00000000000", algorithm="HS256")
        return {"Authorization": "Bearer " + token}
    try:
        deadline = time.monotonic() + 90
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.2)
        if not server.started:
            raise RuntimeError("isolated Agent startup did not finish")
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=160) as client:
            ready = client.get("/ready")
            ready_body = ready.json()
            record("HTTP-READY", ready.status_code == 200 and ready_body.get("retrieval_ready") is True
                   and ready_body.get("intent_ready") is True, http_status=ready.status_code)
            record("HTTP-AUTH", client.get("/api/documents/m0-financial").status_code == 401)
            for name, identity in (("BOB", headers("bob")), ("TENANT", headers(tenant="m0-other"))):
                response = client.get("/api/documents/m0-financial", headers=identity)
                record("HTTP-ACL-" + name, response.status_code == 404, http_status=response.status_code)
            forged = dict(headers(), **{"X-User-Id": "bob", "X-Tenant-Id": "m0-other"})
            record("HTTP-IDENTITY", client.get("/api/documents/m0-financial", headers=forged).status_code == 200)
            source = client.get("/api/documents/m0-financial/source", headers=headers())
            record("HTTP-SOURCE", source.status_code == 200 and source.content.startswith(b"%PDF"), http_status=source.status_code)
            for identity, query, expected in (
                ("HTTP-QA", "What was the Synthetic Financial Report revenue in 2025? Include the number and full currency unit.", "1,234"),
                ("HTTP-MULTITURN", "What was its revenue in 2024? Include the number and full currency unit.", "1,000"),
            ):
                start = time.perf_counter()
                response = client.post("/api/chat", headers=headers(), json={"query": query, "session_id": "m0-real-model-session",
                    "retrieval_mode": "bm25", "filters": {"doc_ids": ["m0-financial"]}, "is_first_message": False})
                body = response.json()
                answer = body.get("answer", "")
                citations = body.get("citations", [])
                record(identity, response.status_code == 200 and body.get("status") == "success" and expected in answer
                       and bool(citations) and all(c.get("doc_id") == "m0-financial" for c in citations),
                       http_status=response.status_code, response=body, elapsed_ms=round((time.perf_counter() - start) * 1000, 2))
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        report = {"schema_version": "knowledge.live_agent_baseline.v1", "created_at": datetime.now(timezone.utc).isoformat(),
            "model": args.model, "profile": "jwt-sqlite-real-bm25-real-model", "config": config, "results": results,
            "limitations": ["Not production hybrid/vector profile", "No BFF/browser execution", "Seeded projection; upload pipeline verified separately", "Small latency sample; no non-inferiority claim"],
            "human_review_status": "pending"}
        (args.output / "live_agent_baseline.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"executed": len(results), "pass": sum(r["status"] == "pass" for r in results), "fail": sum(r["status"] == "fail" for r in results)}))
    return 0 if results and all(r["status"] == "pass" for r in results) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--embedding", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(run(parser.parse_args()))
