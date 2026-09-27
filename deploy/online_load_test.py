from __future__ import annotations

import argparse
import html
import json
import math
import statistics
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import requests

from production_e2e_eval import read_env, token


CASES = (
    ("bm25", "API Contract 中 POST /api/chat 的当前阶段是什么？"),
    ("vector", "Query Understanding 组件的主要目的和组成是什么？请给出来源。"),
    ("hybrid", "ToolExecutor 如何执行工具调用并返回结果？请引用依据。"),
)


def percentile(values: list[float], percent: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(percent / 100 * len(ordered)) - 1)
    return round(ordered[index], 1)


def request_once(base: str, headers: dict[str, str], timeout: float, index: int) -> dict:
    retrieval_mode, query = CASES[index % len(CASES)]
    started = time.perf_counter()
    try:
        response = requests.post(
            f"{base}/api/chat",
            headers=headers,
            json={
                "query": query,
                "mode": "chat",
                "retrieval_mode": retrieval_mode,
                "top_k": 5,
                "session_id": f"load-{uuid.uuid4().hex}",
            },
            timeout=timeout,
        )
        latency = round((time.perf_counter() - started) * 1000, 1)
        body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        answer = body.get("answer") or ""
        citations = body.get("citations") or []
        status = str(body.get("status") or "")
        passed = response.status_code == 200 and status in {"success", "clarification_required"} and len(answer.strip()) >= 20
        error = "" if passed else f"HTTP {response.status_code}; status={status}; message={body.get('message', '')}"
        return {
            "passed": passed,
            "latency_ms": latency,
            "http_status": response.status_code,
            "status": status,
            "trace_id": body.get("trace_id", ""),
            "retrieval_mode": retrieval_mode,
            "answer_length": len(answer),
            "citation_count": len(citations),
            "error": error,
        }
    except Exception as exc:
        return {
            "passed": False,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            "http_status": 0,
            "status": "exception",
            "trace_id": "",
            "retrieval_mode": retrieval_mode,
            "answer_length": 0,
            "citation_count": 0,
            "error": f"{type(exc).__name__}: {exc}",
        }


def run_stage(base: str, headers_pool: list[dict[str, str]], concurrency: int, requests_count: int, timeout: float) -> dict:
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="qa-load") as executor:
        futures = [executor.submit(request_once, base, headers_pool[index % len(headers_pool)], timeout, index) for index in range(requests_count)]
        results = [future.result() for future in as_completed(futures)]
    duration = time.perf_counter() - started
    latencies = [row["latency_ms"] for row in results]
    passed = sum(row["passed"] for row in results)
    errors: dict[str, int] = {}
    for row in results:
        if row["error"]:
            errors[row["error"]] = errors.get(row["error"], 0) + 1
    return {
        "concurrency": concurrency,
        "requests": requests_count,
        "passed": passed,
        "failed": requests_count - passed,
        "success_rate": round(passed / requests_count, 4),
        "duration_seconds": round(duration, 2),
        "throughput_rps": round(requests_count / duration, 3),
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
        "p99_ms": percentile(latencies, 99),
        "max_ms": round(max(latencies), 1),
        "average_ms": round(statistics.mean(latencies), 1),
        "errors": errors,
        "results": sorted(results, key=lambda row: row["latency_ms"]),
    }


def render_html(summary: dict) -> str:
    rows = "".join(
        "<tr>"
        f"<td>{stage['concurrency']}</td><td>{stage['requests']}</td>"
        f"<td>{stage['passed']}/{stage['requests']}</td><td>{stage['success_rate'] * 100:.1f}%</td>"
        f"<td>{stage['throughput_rps']}</td><td>{stage['p50_ms']}</td>"
        f"<td>{stage['p95_ms']}</td><td>{stage['p99_ms']}</td><td>{stage['max_ms']}</td>"
        f"<td>{html.escape(json.dumps(stage['errors'], ensure_ascii=False))}</td></tr>"
        for stage in summary["stages"]
    )
    return f"""<!doctype html><meta charset="utf-8"><title>在线问答并发压力测试</title>
<style>body{{font-family:Arial;margin:24px;color:#172033}}table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #d8dee9;padding:8px;text-align:left}}th{{background:#eef2f7}}.ok{{color:#08783e}}.bad{{color:#b42318}}</style>
<h1>在线问答并发压力测试</h1>
<p class="{'ok' if summary['passed'] else 'bad'}">总体结果：{'PASS' if summary['passed'] else 'FAIL'}；最低成功率阈值 {summary['thresholds']['min_success_rate'] * 100:.1f}%；P95 阈值 {summary['thresholds']['max_p95_ms']} ms</p>
<table><tr><th>并发</th><th>请求数</th><th>通过</th><th>成功率</th><th>吞吐 RPS</th><th>P50 ms</th><th>P95 ms</th><th>P99 ms</th><th>最大 ms</th><th>错误</th></tr>{rows}</table>"""


def main() -> int:
    parser = argparse.ArgumentParser(description="在线问答并发压力测试")
    parser.add_argument("--agent", default="http://localhost:8000")
    parser.add_argument("--env", default="agent/.env")
    parser.add_argument("--output", default="deploy/test-reports")
    parser.add_argument("--concurrency", default="10,50,100", help="逗号分隔的并发级别")
    parser.add_argument("--requests-per-level", type=int, default=0, help="每级请求数；0 表示等于并发数")
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--min-success-rate", type=float, default=0.95)
    parser.add_argument("--max-p95-ms", type=float, default=180000)
    parser.add_argument("--cooldown-seconds", type=float, default=35, help="并发级别之间的上游模型冷却时间")
    args = parser.parse_args()

    env = read_env(Path(args.env))
    missing = [key for key in ("JWT_SECRET", "JWT_ISSUER", "JWT_AUDIENCE") if not env.get(key)]
    if missing:
        raise SystemExit(f"Missing settings: {', '.join(missing)}")
    ready = requests.get(f"{args.agent}/ready", timeout=15)
    if ready.status_code != 200 or ready.json().get("status") != "ready":
        raise SystemExit(f"Agent is not ready: HTTP {ready.status_code} {ready.text[:500]}")

    run_id = uuid.uuid4().hex[:10]
    levels = [int(value.strip()) for value in args.concurrency.split(",") if value.strip()]
    if not levels or any(level < 1 for level in levels):
        raise SystemExit("Concurrency levels must be positive integers")
    max_requests = max(args.requests_per_level or level for level in levels)
    headers_pool = [
        {"Authorization": f"Bearer {token(env, f'load-user-{run_id}-{index}', f'load-{run_id}')}"}
        for index in range(max_requests)
    ]

    stages = []
    for index, level in enumerate(levels):
        if index and args.cooldown_seconds > 0:
            print(f"Cooling down upstream LLM for {args.cooldown_seconds:g}s ...", flush=True)
            time.sleep(args.cooldown_seconds)
        count = args.requests_per_level or level
        print(f"Running concurrency={level}, requests={count} ...", flush=True)
        stages.append(run_stage(args.agent, headers_pool, level, count, args.timeout))

    passed = all(stage["success_rate"] >= args.min_success_rate and stage["p95_ms"] <= args.max_p95_ms for stage in stages)
    summary = {
        "generated_at": datetime.now().isoformat(),
        "passed": passed,
        "agent": args.agent,
        "thresholds": {"min_success_rate": args.min_success_rate, "max_p95_ms": args.max_p95_ms},
        "stages": stages,
    }
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = output / f"online-load-{stamp}.json"
    html_path = output / f"online-load-{stamp}.html"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    html_path.write_text(render_html(summary), encoding="utf-8")
    print(f"JSON: {json_path}\nHTML: {html_path}\nPassed: {passed}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
