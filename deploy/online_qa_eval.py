from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import time
from datetime import datetime
from pathlib import Path

import requests


def score_answer(answer: str, citations: list[dict], case: dict, status: str) -> tuple[float, dict]:
    text = answer or ""
    lower = text.lower()
    keywords = case.get("required_keywords", [])
    keyword_hits = sum(1 for word in keywords if word.lower() in lower)
    keyword_score = keyword_hits / len(keywords) if keywords else 1.0
    citation_score = min(len(citations) / max(case.get("min_citations", 0), 1), 1.0) if case.get("min_citations", 0) else 1.0
    structure_score = 1.0 if len(text.strip()) >= 20 else 0.0
    status_score = 1.0 if status in {"success", "ok"} else 0.0
    quality = round(0.35 * keyword_score + 0.30 * citation_score + 0.20 * structure_score + 0.15 * status_score, 4)
    return quality, {"keyword_score": keyword_score, "citation_score": citation_score, "structure_score": structure_score, "status_score": status_score}


def main() -> int:
    parser = argparse.ArgumentParser(description="在线问答性能与质量评测")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--token", default=os.getenv("AGENT_JWT", ""))
    parser.add_argument("--cases", default=str(Path(__file__).with_name("online_qa_cases.json")))
    parser.add_argument("--output", default="D:/bank_agent/deploy/test-reports")
    parser.add_argument("--case-id", action="append", default=[], help="只运行指定用例，可重复传入")
    parser.add_argument("--timeout-seconds", type=float, default=180.0, help="单个在线问答请求超时秒数")
    args = parser.parse_args()
    if not args.token:
        raise SystemExit("缺少 JWT：请使用 --token 或设置 AGENT_JWT")
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    if args.case_id:
        selected = set(args.case_id)
        cases = [case for case in cases if case.get("id") in selected]
        missing = selected - {case.get("id") for case in cases}
        if missing:
            raise SystemExit(f"Unknown case ids: {', '.join(sorted(missing))}")
    headers = {"Authorization": f"Bearer {args.token}", "Content-Type": "application/json"}
    results = []
    for case in cases:
        started = time.perf_counter()
        first_byte_ms = None
        try:
            response = requests.post(f"{args.base_url}/api/chat", headers=headers, json={"query": case["question"], "top_k": 5, "retrieval_mode": case.get("retrieval_mode", "hybrid")}, timeout=args.timeout_seconds, stream=True)
            first_byte_ms = (time.perf_counter() - started) * 1000
            payload = response.json()
            total_ms = (time.perf_counter() - started) * 1000
            answer = payload.get("answer", "")
            citations = payload.get("citations", []) or []
            status = payload.get("status", "http_error") if response.ok else f"http_{response.status_code}"
            quality, components = score_answer(answer, citations, case, status)
            passed = response.ok and quality >= case.get("min_quality_score", 0.0) and len(citations) >= case.get("min_citations", 0)
            detail = ""
        except Exception as exc:
            total_ms = (time.perf_counter() - started) * 1000
            answer, citations, status, quality, components, passed, detail = "", [], "error", 0.0, {}, False, str(exc)
        results.append({"id": case["id"], "category": case.get("category", ""), "question": case["question"], "passed": passed, "status": status, "first_byte_ms": round(first_byte_ms or total_ms, 1), "total_ms": round(total_ms, 1), "answer_length": len(answer), "citation_count": len(citations), "quality_score": quality, "components": components, "detail": detail, "answer": answer, "citations": citations})
    out = Path(args.output); out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    summary = {"generated_at": datetime.now().isoformat(), "case_count": len(results), "passed": sum(1 for row in results if row["passed"]), "pass_rate": round(sum(1 for row in results if row["passed"]) / len(results), 4) if results else 0, "p50_total_ms": round(statistics.median([row["total_ms"] for row in results]), 1) if results else 0, "p95_total_ms": round(sorted(row["total_ms"] for row in results)[max(0, math.ceil(len(results) * .95) - 1)], 1) if results else 0, "results": results}
    json_path = out / f"online-qa-{stamp}.json"; html_path = out / f"online-qa-{stamp}.html"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    rows = "".join(f"<tr><td>{r['id']}</td><td>{r['category']}</td><td>{'通过' if r['passed'] else '失败'}</td><td>{r['first_byte_ms']}</td><td>{r['total_ms']}</td><td>{r['citation_count']}</td><td>{r['quality_score']}</td><td>{r['detail']}</td></tr>" for r in results)
    html_path.write_text(f"<html><meta charset='utf-8'><title>在线问答评测</title><style>body{{font-family:Arial;margin:24px}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ddd;padding:8px}}th{{background:#f3f4f6}}</style><h1>Agent 在线问答评测</h1><p>通过率：{summary['passed']}/{summary['case_count']}；P50：{summary['p50_total_ms']} ms；P95：{summary['p95_total_ms']} ms</p><table><tr><th>ID</th><th>类别</th><th>结果</th><th>首字节(ms)</th><th>总耗时(ms)</th><th>引用数</th><th>质量分</th><th>错误</th></tr>{rows}</table></html>", encoding="utf-8")
    print(f"JSON: {json_path}\nHTML: {html_path}\nPassed: {summary['passed']} / {summary['case_count']}\nP50 total: {summary['p50_total_ms']} ms\nP95 total: {summary['p95_total_ms']} ms")
    return 0 if summary["passed"] == summary["case_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
