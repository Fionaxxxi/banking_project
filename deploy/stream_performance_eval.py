from __future__ import annotations

import argparse
import html
import json
import statistics
import time
import uuid
from datetime import datetime
from pathlib import Path

import requests

from unified_eval import generate_token, percentile, read_env

ROOT = Path(__file__).resolve().parents[1]
CASES = [
    "NSFR为什么关注一年期稳定资金？",
    "ECB 2025监管年报中重要机构（SIs）的LCR和NSFR分别是多少？",
    "BIS Basel III监测报告中Group 1和Group 2银行的加权平均LCR、NSFR分别是多少？",
]


def run_case(base_url: str, headers: dict[str, str], question: str, timeout: float) -> dict:
    started = time.perf_counter()
    first_event_ms = None
    first_progress_ms = None
    first_token_ms = None
    done_payload = {}
    token_count = 0
    event = ""
    response = requests.post(
        f"{base_url.rstrip('/')}/api/chat/stream",
        headers=headers,
        json={"query": question, "session_id": f"stream-eval-{uuid.uuid4().hex}", "top_k": 5, "retrieval_mode": "hybrid"},
        stream=True,
        timeout=timeout,
    )
    response.raise_for_status()
    for raw in response.iter_lines(decode_unicode=True):
        if not raw:
            continue
        elapsed = round((time.perf_counter() - started) * 1000, 2)
        if first_event_ms is None:
            first_event_ms = elapsed
        if raw.startswith("event:"):
            event = raw.split(":", 1)[1].strip()
            if event == "progress" and first_progress_ms is None:
                first_progress_ms = elapsed
            continue
        if not raw.startswith("data:"):
            continue
        payload = json.loads(raw.split(":", 1)[1].strip())
        if event == "token":
            token_count += 1
            if first_token_ms is None:
                first_token_ms = elapsed
        elif event == "done":
            done_payload = payload
    total_ms = round((time.perf_counter() - started) * 1000, 2)
    return {
        "question": question,
        "passed": response.status_code == 200 and done_payload.get("status") == "success" and token_count > 0,
        "http_status": response.status_code,
        "first_event_ms": first_event_ms or total_ms,
        "first_progress_ms": first_progress_ms or total_ms,
        "first_answer_token_ms": first_token_ms or total_ms,
        "total_ms": total_ms,
        "token_event_count": token_count,
        "trace_id": done_payload.get("trace_id", ""),
        "performance_metrics": done_payload.get("performance_metrics") or {},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="SSE perceived latency and answer-token latency evaluation")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--env", default=str(ROOT / "agent" / ".env"))
    parser.add_argument("--output", default=str(ROOT / "deploy" / "test-reports"))
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    token = generate_token(read_env(Path(args.env)), "stream-performance-eval")
    headers = {"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}
    rows = [run_case(args.base_url, headers, question, args.timeout) for question in CASES]
    summary = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "passed": all(row["passed"] for row in rows),
        "case_count": len(rows),
        "first_progress_p50_ms": percentile([row["first_progress_ms"] for row in rows], .5),
        "first_progress_p95_ms": percentile([row["first_progress_ms"] for row in rows], .95),
        "first_answer_token_p50_ms": percentile([row["first_answer_token_ms"] for row in rows], .5),
        "first_answer_token_p95_ms": percentile([row["first_answer_token_ms"] for row in rows], .95),
        "total_p50_ms": percentile([row["total_ms"] for row in rows], .5),
        "total_p95_ms": percentile([row["total_ms"] for row in rows], .95),
        "results": rows,
        "note": "first_progress is immediate SSE feedback; first_answer_token is not provider TTFT because the current LLM client returns a complete answer before token chunking.",
    }
    output = Path(args.output); output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = output / f"stream-performance-{stamp}.json"
    html_path = output / f"stream-performance-{stamp}.html"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    rows_html = "".join(f"<tr><td>{html.escape(r['question'])}</td><td>{r['passed']}</td><td>{r['first_progress_ms']}</td><td>{r['first_answer_token_ms']}</td><td>{r['total_ms']}</td><td>{r['token_event_count']}</td></tr>" for r in rows)
    html_path.write_text(f"<!doctype html><meta charset='utf-8'><title>流式性能评测</title><style>body{{font-family:Arial;margin:24px}}table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #ddd;padding:8px}}</style><h1>流式性能评测</h1><p>即时进度 P95：{summary['first_progress_p95_ms']} ms；首个答案片段 P95：{summary['first_answer_token_p95_ms']} ms；总耗时 P95：{summary['total_p95_ms']} ms</p><p>{html.escape(summary['note'])}</p><table><tr><th>问题</th><th>通过</th><th>首进度 ms</th><th>首答案片段 ms</th><th>总耗时 ms</th><th>片段数</th></tr>{rows_html}</table>", encoding="utf-8")
    print(f"JSON: {json_path}\nHTML: {html_path}\nPassed: {summary['passed']}")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())