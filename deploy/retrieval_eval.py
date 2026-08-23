from __future__ import annotations
import argparse, json, os, statistics, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["AUTHZ_DB_PATH"] = str(ROOT / ".tmp" / "retrieval-eval-authz.sqlite3")
for path in (ROOT / "toolset", ROOT / "data-pipeline", ROOT / "data-persistence", ROOT / "agent"):
    sys.path.insert(0, str(path))

from tool_layer.search_tool import SearchTool
from retrieval.reranker import EmbeddingReranker


def main() -> int:
    parser = argparse.ArgumentParser(description="Hierarchical RAG retrieval evaluation")
    parser.add_argument("--dataset", default="evals/retrieval_quality.json")
    parser.add_argument("--mode", default="hybrid", choices=["bm25", "vector", "hybrid"])
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--output", default="deploy/test-reports/retrieval-eval-latest.json")
    args = parser.parse_args()
    cases = json.loads((ROOT / args.dataset).read_text(encoding="utf-8"))
    tool, rows, latencies = SearchTool(reranker=EmbeddingReranker(), rerank_modes={"bm25", "vector", "hybrid"}), [], []
    for case in cases:
        started = time.perf_counter()
        try:
            results = tool.search(case["query"], top_k=args.top_k, mode=args.mode)
            error = ""
        except Exception as exc:
            results, error = [], str(exc)
        latency = round((time.perf_counter() - started) * 1000, 1); latencies.append(latency)
        expected = {value.lower() for value in case.get("expected_titles", [])}
        ranks = [index for index, item in enumerate(results, 1) if str(item.get("title", "")).lower() in expected]
        parent_ids = {item.get("parent_id") or f"{item.get('doc_id')}:legacy" for item in results}
        rows.append({"id":case["id"],"passed":bool(ranks),"rank":min(ranks) if ranks else None,"latency_ms":latency,"result_count":len(results),"parent_diversity":round(len(parent_ids)/len(results),3) if results else 0,"titles":[item.get("title") for item in results],"error":error})
    passed = sum(row["passed"] for row in rows)
    summary = {"passed":passed,"total":len(rows),"recall_at_k":round(passed/len(rows),4) if rows else 0,"mrr":round(sum(1/row["rank"] for row in rows if row["rank"])/len(rows),4) if rows else 0,"p50_ms":round(statistics.median(latencies),1) if latencies else 0,"results":rows}
    output = ROOT / args.output; output.parent.mkdir(parents=True, exist_ok=True); output.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"Recall@{args.top_k}: {summary['recall_at_k']:.2%}  MRR: {summary['mrr']:.4f}  Passed: {passed}/{len(rows)}")
    print(f"JSON: {output}")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
