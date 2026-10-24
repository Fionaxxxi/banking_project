"""Parse downloaded originals into a staged corpus without changing live indexes."""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for name in ("data-pipeline", "data-persistence", "toolset", "agent"):
    sys.path.insert(0, str(ROOT / name))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    from parsers.registry import parse_file
    from pipeline.chunker import chunk_from_blocks, chunk_text
    records = json.loads((ROOT / "datasets/finance_zh_v1/manifest.json").read_text(encoding="utf-8"))["records"]
    results = []
    for row in records:
        if row["status"] != "downloaded":
            continue
        source = ROOT / row["path"]
        if hashlib.sha256(source.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError(f"hash mismatch: {row['id']}")
        started = time.monotonic()
        output = args.output / f"zh-v1-{row['id']}.json"
        try:
            if output.exists():
                doc = json.loads(output.read_text(encoding="utf-8"))
                if doc.get("metadata", {}).get("source_sha256") != row["sha256"]:
                    raise ValueError("staged source hash is stale; rebuild this document explicitly")
            else:
                parsed = parse_file(str(source))
                if isinstance(parsed, list):
                    if len(parsed) != 1:
                        raise ValueError("expected one source document")
                    parsed = parsed[0]
                parsed.doc_id = f"zh-v1-{row['id']}"
                parsed.title = row["title"]
                parsed.address = row["source_url"]
                parsed.source_url = row["source_url"]
                parsed.access_resource_id = parsed.doc_id
                parsed.metadata.update(source_type="local", corpus_version="finance_zh_v1", language="zh",
                    repository_path=row["path"], filename=source.name, source_sha256=row["sha256"],
                    period=row["period"], origin=row["origin"], use_scope=row["use_scope"])
                parsed.metadata["chunking_profile"] = "block-aware-500-semantic-off"
                parsed.chunks = chunk_from_blocks(parsed.content_blocks, parsed.doc_id, chunk_size=500, overlap=100, semantic_embedder=False) if parsed.content_blocks else chunk_text(parsed.content, parsed.doc_id, chunk_size=500, overlap=100)
                if not parsed.chunks:
                    raise ValueError("empty extraction")
                doc = parsed.model_dump(mode="json")
                output.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            text = doc.get("content", "")
            result = dict(id=row["id"], status="parsed", chunks=len(doc["chunks"]), blocks=len(doc.get("content_blocks", [])),
                chinese_characters=sum('\u3400' <= c <= '\u9fff' for c in text), seconds=round(time.monotonic()-started, 2))
        except Exception as exc:
            result = dict(id=row["id"], status="parse_failed", error=f"{type(exc).__name__}: {exc}")
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        (args.output.parent / "preparation_report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
