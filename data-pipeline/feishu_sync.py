"""Feishu/Lark Wiki incremental synchronizer with ACL and deletion propagation."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
for item in (HERE, REPO, REPO / "agent", REPO / "toolset", REPO / "data-persistence"):
    if str(item) not in sys.path:
        sys.path.insert(0, str(item))

LOGGER = logging.getLogger("feishu_sync")
ENV_PATH = HERE / ".feishu.env"
STATE_DIR = HERE / "data" / "feishu-sync"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_config(path: Path = ENV_PATH) -> dict[str, str]:
    values = dict(os.environ)
    if path.exists():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    required = ["FEISHU_APP_ID", "FEISHU_APP_SECRET"]
    missing = [key for key in required if not values.get(key)]
    if missing:
        raise ValueError(f"missing Feishu settings: {', '.join(missing)}")
    return {
        "app_id": values["FEISHU_APP_ID"],
        "app_secret": values["FEISHU_APP_SECRET"],
        "base_url": values.get("FEISHU_BASE_URL", "https://open.feishu.cn").rstrip("/"),
        "web_base_url": values.get("FEISHU_WEB_BASE_URL", "https://feishu.cn").rstrip("/"),
        "tenant_id": values.get("FEISHU_TENANT_ID", "default"),
        "visibility": values.get("FEISHU_VISIBILITY", "all"),
        "subject_ids": values.get("FEISHU_SUBJECT_IDS", ""),
        "permission_sync": values.get("FEISHU_PERMISSION_SYNC", "false").lower() in {"1", "true", "yes", "on"},
        "permission_map": values.get("FEISHU_PERMISSION_MAP", ""),
    }


class FeishuClient:
    def __init__(self, config: dict[str, str], session: requests.Session | None = None):
        self.config = config
        self.session = session or requests.Session()
        self._token = ""
        self._expires_at = 0.0

    def token(self) -> str:
        if self._token and time.time() < self._expires_at - 60:
            return self._token
        response = self.session.post(
            f"{self.config['base_url']}/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": self.config["app_id"], "app_secret": self.config["app_secret"]}, timeout=30,
        )
        response.raise_for_status()
        body = response.json()
        if body.get("code", 0) != 0 or not body.get("tenant_access_token"):
            raise RuntimeError(f"Feishu authentication failed: {body.get('msg', body)}")
        self._token = body["tenant_access_token"]
        self._expires_at = time.time() + int(body.get("expire", 7200))
        return self._token

    def get(self, path: str, params: dict | None = None) -> dict:
        for attempt in range(5):
            response = self.session.get(
                f"{self.config['base_url']}{path}", params=params,
                headers={"Authorization": f"Bearer {self.token()}"}, timeout=30,
            )
            if response.status_code == 429:
                time.sleep(2 ** attempt)
                continue
            response.raise_for_status()
            body = response.json()
            if body.get("code", 0) != 0:
                raise RuntimeError(f"Feishu API failed code={body.get('code')}: {body.get('msg', '')}")
            return body.get("data", {})
        raise RuntimeError("Feishu API rate limit retry exhausted")

    def list_nodes(self, space_id: str, parent_node_token: str = "") -> list[dict]:
        nodes: list[dict] = []
        page_token = ""
        while True:
            params: dict[str, Any] = {"page_size": 50}
            if parent_node_token:
                params["parent_node_token"] = parent_node_token
            if page_token:
                params["page_token"] = page_token
            data = self.get(f"/open-apis/wiki/v2/spaces/{space_id}/nodes", params)
            batch = data.get("items", [])
            nodes.extend(batch)
            if not data.get("has_more"):
                break
            page_token = data.get("page_token", "")
        return nodes

    def walk_nodes(self, space_id: str) -> list[dict]:
        result: list[dict] = []
        queue = [""]
        seen: set[str] = set()
        while queue:
            parent = queue.pop(0)
            for node in self.list_nodes(space_id, parent):
                token = str(node.get("node_token", ""))
                if not token or token in seen:
                    continue
                seen.add(token)
                result.append(node)
                if node.get("has_child"):
                    queue.append(token)
        return result

    def document_meta(self, document_id: str) -> dict:
        return self.get(f"/open-apis/docx/v1/documents/{document_id}").get("document", {})

    def document_blocks(self, document_id: str) -> list[dict]:
        blocks: list[dict] = []
        page_token = ""
        while True:
            params = {"page_size": 500, "document_revision_id": -1}
            if page_token:
                params["page_token"] = page_token
            data = self.get(f"/open-apis/docx/v1/documents/{document_id}/blocks", params)
            blocks.extend(data.get("items", []))
            if not data.get("has_more"):
                break
            page_token = data.get("page_token", "")
        return blocks

    def permission_members(self, document_id: str) -> list[dict]:
        members: list[dict] = []
        page_token = ""
        while True:
            params = {"type": "docx", "page_size": 100}
            if page_token:
                params["page_token"] = page_token
            data = self.get(f"/open-apis/drive/v1/permissions/{document_id}/members", params)
            members.extend(data.get("items", []))
            if not data.get("has_more"):
                return members
            page_token = data.get("page_token", "")


def _elements_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_elements_text(item) for item in value)
    if not isinstance(value, dict):
        return ""
    run = value.get("text_run")
    if isinstance(run, dict):
        return str(run.get("content", ""))
    equation = value.get("equation")
    if isinstance(equation, dict):
        return str(equation.get("content", ""))
    mention = value.get("mention_user") or value.get("mention_doc")
    if isinstance(mention, dict):
        return str(mention.get("name") or mention.get("title") or "")
    return "".join(_elements_text(item) for item in value.values())


def blocks_to_markdown(blocks: list[dict]) -> str:
    """Render common Feishu Docx blocks while retaining readable table-cell evidence."""
    lines: list[str] = []
    for block in blocks:
        block_type = int(block.get("block_type", 0) or 0)
        field = next((key for key in block if key not in {"block_id", "block_type", "parent_id", "children"} and isinstance(block[key], dict)), "")
        payload = block.get(field, {}) if field else {}
        text = _elements_text(payload.get("elements", payload)).strip()
        if block_type in range(3, 12) and text:
            lines.append(f"{'#' * min(block_type - 2, 6)} {text}")
        elif block_type == 12 and text:
            lines.append(f"- {text}")
        elif block_type == 13 and text:
            lines.append(f"1. {text}")
        elif block_type == 22:
            lines.append("---")
        elif block_type == 31:
            lines.append("\n<!-- 飞书表格 -->")
        elif block_type == 32 and text:
            lines.append(f"| {text} |")
        elif text:
            lines.append(text)
    return "\n\n".join(lines).strip()


def _doc_id(obj_token: str) -> str:
    return f"feishu-{hashlib.sha256(obj_token.encode()).hexdigest()[:24]}"


def _ingest_docx(client: FeishuClient, node: dict, space_id: str, config: dict[str, str]) -> tuple[str, int]:
    from models.document import BlockType, ContentBlock, Document
    from pipeline.chunker import chunk_from_blocks, chunk_text
    from pipeline.embedder import embed_texts
    from storage.document_store import save_document
    from storage.milvus_store import MilvusStore
    from agent.authz.store import permission_store

    obj_token = str(node["obj_token"])
    blocks = client.document_blocks(obj_token)
    markdown = blocks_to_markdown(blocks)
    if not markdown:
        raise ValueError(f"Feishu document has no extractable content: {obj_token}")
    doc_id = _doc_id(obj_token)
    title = str(node.get("title") or obj_token)
    source_url = f"{config['web_base_url']}/wiki/{node.get('node_token', '')}"
    content_blocks = [ContentBlock(block_type=BlockType.PARAGRAPH, text=section) for section in markdown.split("\n\n") if section.strip()]
    document = Document(
        doc_id=doc_id, title=title, content=markdown, space=f"feishu:{space_id}", address=source_url,
        last_updated=_now(), source_url=source_url, content_blocks=content_blocks,
        metadata={"source_type": "feishu", "space_id": space_id, "node_token": node.get("node_token"), "obj_token": obj_token, "obj_type": node.get("obj_type")},
        access_resource_id=doc_id,
    )
    document.chunks = chunk_from_blocks(content_blocks, doc_id, chunk_size=500, overlap=100) if content_blocks else chunk_text(markdown, doc_id)
    texts = [chunk.text for chunk in document.chunks]
    vectors = embed_texts(texts)
    MilvusStore().delete_by_doc_ids([doc_id])
    MilvusStore().insert_chunks(vectors, [chunk.chunk_id for chunk in document.chunks], texts, [doc_id] * len(texts), [chunk.index for chunk in document.chunks], [source_url] * len(texts))
    save_document(doc_id, document.model_dump(mode="json"))
    subjects = [item.strip() for item in config["subject_ids"].split(",") if item.strip()]
    if config.get("permission_sync"):
        from permission_mapping import load_mapping, map_principals
        principals = []
        for member in client.permission_members(obj_token):
            member_type = str(member.get("member_type", ""))
            kind = "user" if member_type in {"openid", "userid", "email"} else "group"
            principals.append({"type": kind, "id": member.get("member_id")})
        entries = map_principals("feishu", principals, load_mapping(config.get("permission_map")))
        permission_store.set_document_acl_entries(doc_id, config["tenant_id"], title, entries)
    else:
        permission_store.set_document_acl(doc_id, config["tenant_id"], title, config["visibility"], subjects)
    return doc_id, len(document.chunks)


def _atomic_save(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def synchronize(space_id: str, *, config: dict[str, str] | None = None, client: FeishuClient | None = None, state_dir: Path = STATE_DIR) -> dict:
    from storage.document_store import delete_document
    from storage.milvus_store import MilvusStore
    from retrieval.bm25_index import BM25Index
    from agent.authz.store import permission_store

    config = config or load_config()
    client = client or FeishuClient(config)
    state_path = state_dir / f"{space_id}.json"
    lock_path = state_dir / f"{space_id}.lock"
    state_dir.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(descriptor)
    except FileExistsError as exc:
        raise RuntimeError(f"Feishu sync already running for space {space_id}") from exc
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"nodes": {}, "runs": []}
    started = _now()
    try:
        all_nodes = client.walk_nodes(space_id)
        nodes = [node for node in all_nodes if node.get("obj_type") == "docx"]
        unsupported = [{"node_token": node.get("node_token"), "title": node.get("title", ""), "obj_type": node.get("obj_type", "")} for node in all_nodes if node.get("obj_type") != "docx"]
        current: dict[str, dict] = {}
        changed: list[str] = []
        chunk_count = 0
        for node in nodes:
            token = str(node["node_token"])
            meta = client.document_meta(str(node["obj_token"]))
            revision = int(meta.get("revision_id", 0) or 0)
            previous = state.get("nodes", {}).get(token, {})
            if int(previous.get("revision", -1)) != revision:
                doc_id, chunks = _ingest_docx(client, node, space_id, config)
                changed.append(token); chunk_count += chunks
            else:
                doc_id = previous["doc_id"]
            current[token] = {"obj_token": node["obj_token"], "doc_id": doc_id, "revision": revision, "title": node.get("title", ""), "synced_at": _now()}
        deleted = sorted(set(state.get("nodes", {})) - set(current))
        deleted_doc_ids = [state["nodes"][token]["doc_id"] for token in deleted]
        if deleted_doc_ids:
            MilvusStore().delete_by_doc_ids(deleted_doc_ids)
            for doc_id in deleted_doc_ids:
                delete_document(doc_id); permission_store.delete_document_acl(doc_id)
        bm25 = BM25Index(); bm25.build_from_documents(); bm25.save(BM25Index.default_index_path())
        run = {"started_at": started, "finished_at": _now(), "status": "success", "space_id": space_id, "total_nodes": len(all_nodes), "total_docx": len(nodes), "unsupported_nodes": unsupported, "changed_nodes": changed, "deleted_nodes": deleted, "deleted_doc_ids": deleted_doc_ids, "new_chunks": chunk_count}
        state["nodes"] = current; state["last_run"] = run; state["runs"] = (state.get("runs", []) + [run])[-100:]
        _atomic_save(state_path, state)
        return run
    except Exception as exc:
        run = {"started_at": started, "finished_at": _now(), "status": "failed", "space_id": space_id, "error": str(exc)}
        state["last_run"] = run; state["runs"] = (state.get("runs", []) + [run])[-100:]
        _atomic_save(state_path, state)
        raise
    finally:
        lock_path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="飞书知识库增量同步")
    parser.add_argument("space_id")
    parser.add_argument("--interval-seconds", type=int, default=0)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    while True:
        LOGGER.info("Feishu sync result: %s", synchronize(args.space_id))
        if not args.interval_seconds:
            break
        time.sleep(max(args.interval_seconds, 60))


if __name__ == "__main__":
    main()
