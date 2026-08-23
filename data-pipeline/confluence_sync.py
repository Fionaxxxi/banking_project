"""Stateful Confluence incremental synchronizer with deletion propagation and audit state."""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PERSISTENCE = REPO / "data-persistence"
for item in (HERE, REPO, REPO / "agent", REPO / "toolset", PERSISTENCE):
    if str(item) not in sys.path:
        sys.path.insert(0, str(item))

from confluence_pull import get_all_pages, load_creds

LOGGER = logging.getLogger("confluence_sync")
STATE_DIR = HERE / "data" / "confluence-sync"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load(path: Path) -> dict:
    if not path.exists():
        return {"pages": {}, "runs": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _atomic_save(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _document_ids_for_page(page_id: str) -> list[str]:
    docs = PERSISTENCE / "data" / "documents"
    result: list[str] = []
    for path in docs.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if str(data.get("metadata", {}).get("page_id", "")) == str(page_id):
                result.append(path.stem)
        except (OSError, ValueError):
            continue
    return sorted(result)


def _delete_documents(doc_ids: list[str]) -> None:
    from storage.document_store import delete_document
    from storage.milvus_store import MilvusStore
    from retrieval.bm25_index import BM25Index
    from agent.authz.store import permission_store

    MilvusStore().delete_by_doc_ids(doc_ids)
    for doc_id in doc_ids:
        delete_document(doc_id)
        permission_store.delete_document_acl(doc_id)
    bm25 = BM25Index()
    bm25.build_from_documents()
    bm25.save(BM25Index.default_index_path())


def synchronize(space: str, *, state_dir: Path = STATE_DIR, runner=subprocess.run) -> dict:
    """Run one incremental synchronization. ``runner`` is injectable for tests."""
    import requests

    state_path = state_dir / f"{space}.json"
    lock_path = state_dir / f"{space}.lock"
    state_dir.mkdir(parents=True, exist_ok=True)
    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(lock_fd)
    except FileExistsError as exc:
        raise RuntimeError(f"sync already running for space {space}") from exc

    started = _now()
    state = _load(state_path)
    try:
        creds = load_creds()
        session = requests.Session()
        session.auth = (creds["email"], creds["token"])
        session.headers.update({"Accept": "application/json"})
        pages = get_all_pages(session, creds["base"], space)
        current = {str(page["id"]): int(page.get("version", {}).get("number") or 0) for page in pages}
        previous = state.get("pages", {})
        changed = [page_id for page_id, version in current.items() if int(previous.get(page_id, {}).get("version", -1)) != version]
        deleted = sorted(set(previous) - set(current))

        if changed:
            command = [sys.executable, str(HERE / "confluence_pull.py"), space, f"--pages={','.join(changed)}"]
            runner(command, cwd=str(REPO), check=True)
        deleted_doc_ids = [doc_id for page_id in deleted for doc_id in previous[page_id].get("doc_ids", [])]
        if deleted_doc_ids:
            _delete_documents(deleted_doc_ids)

        state["pages"] = {
            page_id: {"version": version, "doc_ids": _document_ids_for_page(page_id), "synced_at": _now()}
            for page_id, version in current.items()
        }
        run = {"started_at": started, "finished_at": _now(), "status": "success", "changed_pages": changed, "deleted_pages": deleted, "deleted_doc_ids": deleted_doc_ids}
        state["last_run"] = run
        state["runs"] = (state.get("runs", []) + [run])[-100:]
        _atomic_save(state_path, state)
        return run
    except Exception as exc:
        run = {"started_at": started, "finished_at": _now(), "status": "failed", "error": str(exc)}
        state["last_run"] = run
        state["runs"] = (state.get("runs", []) + [run])[-100:]
        _atomic_save(state_path, state)
        raise
    finally:
        lock_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("space", nargs="?", default=os.getenv("CONFLUENCE_SPACE", "test"))
    parser.add_argument("--interval-seconds", type=int, default=0)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    while True:
        try:
            LOGGER.info("sync result: %s", synchronize(args.space))
        except Exception:
            LOGGER.exception("Confluence synchronization failed")
            if not args.interval_seconds:
                raise
        if not args.interval_seconds:
            break
        time.sleep(max(args.interval_seconds, 60))


if __name__ == "__main__":
    main()
