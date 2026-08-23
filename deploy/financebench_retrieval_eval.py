from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
for path in (ROOT / "data-pipeline", ROOT / "toolset"):
    sys.path.insert(0, str(path))

from pipeline.embedder import embed_texts
from retrieval.english_analyzer import EnglishAnalyzer


@dataclass
class Passage:
    passage_id: str
    parent_id: str
    doc_name: str
    page: int
    text: str
    chunk_type: str


def read_cases(path: Path, limit: int = 0) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return rows[:limit] if limit else rows


def evidence_pages(cases: list[dict]) -> dict[str, dict]:
    pages: dict[str, dict] = {}
    for case in cases:
        for evidence in case.get("evidence", []):
            doc_name = str(evidence.get("doc_name") or case.get("doc_name") or "unknown")
            page = int(evidence.get("evidence_page_num") or -1)
            parent_id = f"{doc_name}::page::{page}"
            text = str(evidence.get("evidence_text_full_page") or evidence.get("evidence_text") or "").strip()
            if text and (parent_id not in pages or len(text) > len(pages[parent_id]["text"])):
                pages[parent_id] = {"doc_name": doc_name, "page": page, "text": text}
    return pages


def fixed_passages(pages: dict[str, dict], size: int = 700, overlap: int = 100) -> list[Passage]:
    passages: list[Passage] = []
    for parent_id, page in pages.items():
        start = 0
        while start < len(page["text"]):
            text = page["text"][start:start + size]
            passages.append(Passage(
                f"{parent_id}::fixed::{start}", parent_id, page["doc_name"], page["page"], text,
                "table" if _looks_tabular(text) else "text",
            ))
            if start + size >= len(page["text"]):
                break
            start += size - overlap
    return passages


def semantic_parent_passages(pages: dict[str, dict], threshold: float = 0.52, max_chars: int = 900) -> list[Passage]:
    cache = ROOT / ".cache" / f"financebench-semantic-passages-{len(pages)}.json"
    if cache.exists():
        return [Passage(**item) for item in json.loads(cache.read_text(encoding="utf-8"))]
    passages: list[Passage] = []
    prepared = [(parent_id, page, _semantic_units(page["text"])) for parent_id, page in pages.items()]
    flat_units = [unit for _, _, units in prepared for unit in units]
    flat_vectors = np.asarray(embed_texts(flat_units), dtype=np.float32) if flat_units else np.empty((0, 0))
    offset = 0
    for parent_id, page, units in prepared:
        if not units:
            continue
        vectors = flat_vectors[offset:offset + len(units)] if len(units) > 1 else None
        offset += len(units)
        groups: list[list[str]] = []
        current: list[str] = []
        current_len = 0
        for index, unit in enumerate(units):
            boundary = False
            if current:
                similarity = float(np.dot(vectors[index - 1], vectors[index])) if vectors is not None else 1.0
                boundary = (similarity < threshold and current_len >= max_chars // 3) or current_len + len(unit) > max_chars
            if boundary:
                groups.append(current)
                current, current_len = [], 0
            current.append(unit)
            current_len += len(unit) + 1
        if current:
            groups.append(current)
        for index, group in enumerate(groups):
            text = "\n".join(group)
            passages.append(Passage(
                f"{parent_id}::semantic::{index}", parent_id, page["doc_name"], page["page"], text,
                "table" if _looks_tabular(text) else "text",
            ))
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps([item.__dict__ for item in passages], ensure_ascii=False), encoding="utf-8")
    return passages


def _semantic_units(text: str) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    units: list[str] = []
    buffer: list[str] = []
    for line in lines:
        buffer.append(line)
        joined = " ".join(buffer)
        if len(joined) >= 100 or re.search(r"[.!?;:]$", line):
            units.append(joined)
            buffer = []
    if buffer:
        units.append(" ".join(buffer))
    return units


def _looks_tabular(text: str) -> bool:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    numeric = sum(bool(re.search(r"[$%]|\(?-?\d[\d,.]*\)?", line)) for line in lines)
    return len(lines) >= 5 and numeric / len(lines) >= 0.35


def dense_scores(queries: list[str], passages: list[Passage], cache: Path, cache_key: str) -> tuple[np.ndarray, np.ndarray]:
    cache.parent.mkdir(parents=True, exist_ok=True)
    if cache.exists():
        saved = np.load(cache, allow_pickle=False)
        if str(saved["cache_key"]) == cache_key and len(saved["passages"]) == len(passages):
            return saved["queries"], saved["passages"]
    query_vectors = np.asarray(embed_texts(queries), dtype=np.float32)
    passage_vectors = np.asarray(embed_texts([p.text for p in passages]), dtype=np.float32)
    np.savez_compressed(cache, cache_key=np.asarray(cache_key), queries=query_vectors, passages=passage_vectors)
    return query_vectors, passage_vectors


def bm25_scores(queries: list[str], passages: list[Passage]) -> np.ndarray:
    analyzer = EnglishAnalyzer()
    corpus = [analyzer.analyze(f"{p.doc_name} {p.doc_name} {p.text}") for p in passages]
    index = BM25Okapi(corpus)
    return np.asarray([index.get_scores(analyzer.analyze(query)) for query in queries], dtype=np.float32)


def rrf(dense: np.ndarray, lexical: np.ndarray, k: int = 60) -> np.ndarray:
    result = np.zeros_like(dense, dtype=np.float32)
    for row in range(dense.shape[0]):
        for scores in (dense[row], lexical[row]):
            order = np.argsort(-scores)
            result[row, order] += 1.0 / (k + np.arange(1, len(order) + 1))
    return result


def evaluate(name: str, scores: np.ndarray, cases: list[dict], passages: list[Passage], top_k: int) -> dict:
    rows, reciprocal, latencies = [], [], []
    by_reason: dict[str, list[bool]] = defaultdict(list)
    for index, case in enumerate(cases):
        started = time.perf_counter()
        order = np.argsort(-scores[index])
        # Parent-Child aggregation: retain the best child per evidence page.
        selected, seen = [], set()
        for passage_index in order:
            passage = passages[int(passage_index)]
            if passage.parent_id in seen:
                continue
            seen.add(passage.parent_id)
            selected.append(passage)
            if len(selected) == top_k:
                break
        latency = (time.perf_counter() - started) * 1000
        latencies.append(latency)
        expected = {
            f"{str(item.get('doc_name') or case.get('doc_name'))}::page::{int(item.get('evidence_page_num') or -1)}"
            for item in case.get("evidence", [])
        }
        rank = next((rank for rank, item in enumerate(selected, 1) if item.parent_id in expected), None)
        hit = rank is not None
        reciprocal.append(1.0 / rank if rank else 0.0)
        reason = str(case.get("question_reasoning") or case.get("question_type") or "unknown")
        by_reason[reason].append(hit)
        rows.append({
            "id": case.get("financebench_id"), "hit": hit, "rank": rank,
            "question_reasoning": reason, "expected_pages": sorted(expected),
            "retrieved_pages": [item.parent_id for item in selected],
        })
    return {
        "name": name, f"recall_at_{top_k}": round(sum(row["hit"] for row in rows) / len(rows), 4),
        "mrr": round(statistics.mean(reciprocal), 4),
        "ranking_p50_ms": round(statistics.median(latencies), 3),
        "by_reasoning": {key: {"count": len(values), "recall": round(sum(values) / len(values), 4)} for key, values in sorted(by_reason.items())},
        "results": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="FinanceBench open-source evidence-page retrieval benchmark")
    parser.add_argument("--dataset", default="evals/financebench_open_source.jsonl")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--output", default="deploy/test-reports/financebench-retrieval-latest.json")
    args = parser.parse_args()
    dataset = ROOT / args.dataset
    if not dataset.exists():
        raise SystemExit(f"FinanceBench dataset not found: {dataset}")
    cases = read_cases(dataset, args.limit)
    pages = evidence_pages(cases)
    queries = [case["question"] for case in cases]
    started = time.perf_counter()

    fixed = fixed_passages(pages)
    fixed_q, fixed_p = dense_scores(queries, fixed, ROOT / ".cache" / "financebench-fixed.npz", f"v1:{len(cases)}:{len(fixed)}")
    fixed_dense = fixed_q @ fixed_p.T
    fixed_bm25 = bm25_scores(queries, fixed)

    semantic = semantic_parent_passages(pages)
    semantic_q, semantic_p = dense_scores(queries, semantic, ROOT / ".cache" / "financebench-semantic.npz", f"v1:{len(cases)}:{len(semantic)}")
    semantic_dense = semantic_q @ semantic_p.T
    semantic_bm25 = bm25_scores(queries, semantic)
    semantic_hybrid = rrf(semantic_dense, semantic_bm25)
    # Production-style embedding rerank signal and bounded table-intent bonus.
    # Rerank only as a bounded third rank signal. Raw cosine values must not dwarf
    # the RRF score (roughly 0.02-0.03), otherwise hybrid retrieval degenerates to dense-only.
    dense_rank_signal = np.zeros_like(semantic_dense, dtype=np.float32)
    for row in range(semantic_dense.shape[0]):
        order = np.argsort(-semantic_dense[row])
        dense_rank_signal[row, order] = 1.0 / (60 + np.arange(1, len(order) + 1))
    semantic_advanced = semantic_hybrid + 0.25 * dense_rank_signal
    for row, case in enumerate(cases):
        table_intent = bool(re.search(r"amount|percent|ratio|margin|revenue|income|cash|assets|liabilit|expense|fiscal|year", case["question"], re.I))
        if table_intent:
            semantic_advanced[row] += np.asarray([0.0005 if p.chunk_type == "table" else 0.0 for p in semantic], dtype=np.float32)

    evaluations = [
        evaluate("fixed_dense_baseline", fixed_dense, cases, fixed, args.top_k),
        evaluate("fixed_hybrid_baseline", rrf(fixed_dense, fixed_bm25), cases, fixed, args.top_k),
        evaluate("semantic_parent_hybrid", semantic_hybrid, cases, semantic, args.top_k),
        evaluate("semantic_parent_hybrid_rerank", semantic_advanced, cases, semantic, args.top_k),
    ]
    metric = f"recall_at_{args.top_k}"
    baseline, advanced = evaluations[0], evaluations[-1]
    report = {
        "benchmark": "FinanceBench open-source subset",
        "license": "CC BY-NC 4.0",
        "scope_note": "Retrieval over the released evidence-page corpus, not full annual reports and not end-to-end answer accuracy.",
        "cases": len(cases), "unique_evidence_pages": len(pages),
        "fixed_chunks": len(fixed), "semantic_parent_chunks": len(semantic),
        "top_k": args.top_k, "elapsed_seconds": round(time.perf_counter() - started, 1),
        "evaluations": evaluations,
        "comparison": {
            "baseline": baseline["name"], "advanced": advanced["name"],
            "recall_absolute_gain": round(advanced[metric] - baseline[metric], 4),
            "mrr_absolute_gain": round(advanced["mrr"] - baseline["mrr"], 4),
        },
    }
    output = ROOT / args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for item in evaluations:
        print(f"{item['name']}: Recall@{args.top_k}={item[metric]:.2%}, MRR={item['mrr']:.4f}")
    print(f"JSON: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
