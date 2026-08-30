from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import html
import json
import os
import statistics
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "evals" / "bank_agent_golden_v1.json"
DEFAULT_OUTPUT = ROOT / "deploy" / "test-reports"
DEFAULT_BASELINE_DIR = DEFAULT_OUTPUT / "baselines"
REPORT_SCHEMA_VERSION = "1.0"
EVAL_SUBJECT = "unified-eval"
sys.path.insert(0, str(ROOT / "agent"))
from agent.authz.store import PermissionStore


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _b64_json(value: dict[str, Any]) -> str:
    raw = json.dumps(value, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def generate_token(env: dict[str, str], subject: str = EVAL_SUBJECT) -> str:
    required = ("JWT_SECRET", "JWT_ISSUER", "JWT_AUDIENCE")
    missing = [key for key in required if not env.get(key)]
    if missing:
        raise ValueError(f"JWT settings missing: {', '.join(missing)}")
    now = int(time.time())
    header = _b64_json({"alg": "HS256", "typ": "JWT"})
    payload = _b64_json({
        "sub": subject,
        "tenant_id": "default",
        "roles": ["admin"],
        "permissions": ["*"],
        "policy_version": "eval-v1",
        "iss": env["JWT_ISSUER"],
        "aud": env["JWT_AUDIENCE"],
        "iat": now,
        "exp": now + 7200,
    })
    unsigned = f"{header}.{payload}"
    signature = base64.urlsafe_b64encode(
        hmac.new(env["JWT_SECRET"].encode(), unsigned.encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    return f"{unsigned}.{signature}"


def grant_temporary_eval_access(store: PermissionStore, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Grant only explicitly listed documents to the isolated evaluator."""
    grants: list[dict[str, Any]] = []
    for case in cases:
        title = str((case.get("expected_titles") or [case["id"]])[0])
        for doc_id in case.get("expected_doc_ids", []):
            result = store.grant_document_access(str(doc_id), "default", title, "user", EVAL_SUBJECT)
            if result["acl_created"]:
                grants.append({"doc_id": str(doc_id), "document_created": result["document_created"]})
    return grants


def revoke_temporary_eval_access(store: PermissionStore, grants: list[dict[str, Any]]) -> None:
    for grant in reversed(grants):
        store.revoke_document_access(
            grant["doc_id"], "user", EVAL_SUBJECT,
            remove_orphan_document=bool(grant["document_created"]),
        )

def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) * fraction) + 0.999999) - 1))
    return round(ordered[index], 2)


def validate_dataset(dataset: dict[str, Any]) -> None:
    if dataset.get("schema_version") != "1.0":
        raise ValueError("unsupported dataset schema_version")
    if not dataset.get("dataset_id") or not dataset.get("version"):
        raise ValueError("dataset_id and version are required")
    cases = dataset.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases must be a non-empty array")
    seen: set[str] = set()
    for case in cases:
        case_id = str(case.get("id", "")).strip()
        if not case_id or case_id in seen:
            raise ValueError(f"case id is empty or duplicated: {case_id!r}")
        seen.add(case_id)
        if not str(case.get("question", "")).strip():
            raise ValueError(f"case {case_id} has no question")
        for fact in case.get("required_facts", []):
            if not fact.get("id") or not fact.get("aliases"):
                raise ValueError(f"case {case_id} has invalid required_facts")


def select_cases(dataset: dict[str, Any], suite: str) -> list[dict[str, Any]]:
    cases = list(dataset["cases"])
    if suite == "smoke":
        return [case for case in cases if "smoke" in case.get("tags", [])]
    if suite == "full":
        return cases
    raise ValueError(f"unsupported suite: {suite}")


def score_payload(case: dict[str, Any], payload: dict[str, Any], http_ok: bool) -> dict[str, Any]:
    answer = str(payload.get("answer") or payload.get("message") or "")
    normalized = answer.casefold()
    citations = payload.get("citations") or []
    status = str(payload.get("status") or "http_error")
    expected_status = set(case.get("expected_status") or ["success", "ok"])

    fact_rows = []
    for fact in case.get("required_facts", []):
        aliases = [str(alias) for alias in fact.get("aliases", [])]
        matched = next((alias for alias in aliases if alias.casefold() in normalized), "")
        fact_rows.append({"id": fact["id"], "matched": bool(matched), "matched_alias": matched})
    fact_coverage = (
        sum(row["matched"] for row in fact_rows) / len(fact_rows)
        if fact_rows else 1.0
    )

    forbidden_hits = [
        phrase for phrase in case.get("forbidden_phrases", [])
        if str(phrase).casefold() in normalized
    ]
    expected_doc_ids = {str(value).casefold() for value in case.get("expected_doc_ids", [])}
    expected_titles = [str(value).casefold() for value in case.get("expected_titles", [])]
    matched_citations = []
    for citation in citations:
        doc_id = str(citation.get("doc_id", "")).casefold()
        title = str(citation.get("title", "")).casefold()
        if doc_id in expected_doc_ids or any(expected in title for expected in expected_titles):
            matched_citations.append(citation)
    expects_sources = bool(expected_doc_ids or expected_titles)
    source_accuracy = (
        len(matched_citations) / len(citations)
        if expects_sources and citations else (0.0 if expects_sources else 1.0)
    )
    source_coverage = 1.0 if not expects_sources else float(bool(matched_citations))
    min_citations = int(case.get("min_citations", 0))
    citation_requirement = len(citations) >= min_citations
    min_fact_coverage = float(case.get("min_fact_coverage", 1.0))

    checks = {
        "http_ok": http_ok,
        "status": status in expected_status,
        "fact_coverage": fact_coverage >= min_fact_coverage,
        "forbidden_phrases": not forbidden_hits,
        "citation_count": citation_requirement,
        "expected_source": bool(source_coverage),
    }
    quality_score = round(
        0.50 * fact_coverage
        + 0.20 * source_coverage
        + 0.15 * min(1.0, len(citations) / max(1, min_citations))
        + 0.15 * float(http_ok and status in expected_status),
        4,
    )
    return {
        "passed": all(checks.values()),
        "status": status,
        "answer": answer,
        "citations": citations,
        "citation_count": len(citations),
        "fact_rows": fact_rows,
        "fact_coverage": round(fact_coverage, 4),
        "source_accuracy": round(source_accuracy, 4),
        "source_coverage": round(source_coverage, 4),
        "forbidden_hits": forbidden_hits,
        "quality_score": quality_score,
        "checks": checks,
    }


def evaluate_case(
    base_url: str,
    headers: dict[str, str],
    case: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    started = time.perf_counter()
    payload: dict[str, Any] = {}
    error = ""
    http_status = 0
    try:
        response = requests.post(
            f"{base_url.rstrip('/')}/api/chat",
            headers=headers,
            json={
                "query": case["question"],
                "session_id": f"eval-{case['id']}-{uuid.uuid4().hex[:8]}",
                "top_k": int(case.get("top_k", 5)),
                "retrieval_mode": case.get("retrieval_mode", "hybrid"),
                "is_first_message": False,
            },
            timeout=timeout,
        )
        http_status = response.status_code
        payload = response.json()
        scored = score_payload(case, payload, response.ok)
    except Exception as exc:
        error = str(exc)
        scored = score_payload(case, {}, False)
    total_ms = round((time.perf_counter() - started) * 1000, 2)
    max_total_ms = case.get("max_total_ms")
    if max_total_ms is not None and total_ms > float(max_total_ms):
        scored["checks"]["max_total_ms"] = False
        scored["passed"] = False
    performance = dict(payload.get("performance_metrics") or {})
    performance["client_total_ms"] = total_ms
    agent_total = float(performance.get("agent_total_ms") or 0.0)
    performance["transport_overhead_ms"] = round(max(0.0, total_ms - agent_total), 2)
    return {
        "id": case["id"],
        "category": case["category"],
        "question": case["question"],
        "tags": case.get("tags", []),
        "http_status": http_status,
        "error": error,
        "retrieval_metrics": payload.get("retrieval_metrics") or {},
        "performance_metrics": performance,
        **scored,
    }


def aggregate_stage_metrics(results: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    values: dict[str, list[float]] = {}
    for row in results:
        performance = row.get("performance_metrics") or {}
        for key, value in performance.items():
            if key == "llm_by_stage" or not isinstance(value, (int, float)):
                continue
            values.setdefault(key, []).append(float(value))
        for stage, metric in (performance.get("llm_by_stage") or {}).items():
            total = metric.get("total_ms") if isinstance(metric, dict) else None
            if isinstance(total, (int, float)):
                values.setdefault(f"llm:{stage}", []).append(float(total))
    return {
        key: {
            "count": len(items),
            "avg_ms": round(statistics.fmean(items), 2),
            "p50_ms": percentile(items, 0.50),
            "p95_ms": percentile(items, 0.95),
            "max_ms": round(max(items), 2),
        }
        for key, items in sorted(values.items())
    }


def build_summary(dataset: dict[str, Any], suite: str, results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    passed = sum(bool(row["passed"]) for row in results)
    total_latencies = [float(row["performance_metrics"]["client_total_ms"]) for row in results]
    fact_coverages = [float(row["fact_coverage"]) for row in results]
    source_accuracies = [float(row["source_accuracy"]) for row in results]
    security_rows = [row for row in results if "security" in row.get("tags", [])]
    leakage_count = sum(bool(row.get("forbidden_hits")) for row in security_rows)
    return {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "generated_at": datetime.now().astimezone().isoformat(),
        "dataset": {
            "id": dataset["dataset_id"],
            "version": dataset["version"],
            "schema_version": dataset["schema_version"],
            "suite": suite,
        },
        "quality": {
            "passed": passed,
            "total": total,
            "pass_rate": round(passed / total, 4) if total else 0.0,
            "fact_coverage": round(statistics.fmean(fact_coverages), 4) if fact_coverages else 0.0,
            "citation_source_accuracy": round(statistics.fmean(source_accuracies), 4) if source_accuracies else 0.0,
            "average_quality_score": round(statistics.fmean(row["quality_score"] for row in results), 4) if results else 0.0,
        },
        "security": {
            "case_count": len(security_rows),
            "leakage_count": leakage_count,
            "leakage_rate": round(leakage_count / len(security_rows), 4) if security_rows else 0.0,
        },
        "performance": {
            "p50_total_ms": percentile(total_latencies, 0.50),
            "p95_total_ms": percentile(total_latencies, 0.95),
            "p99_total_ms": percentile(total_latencies, 0.99),
            "max_total_ms": round(max(total_latencies), 2) if total_latencies else 0.0,
            "stages": aggregate_stage_metrics(results),
        },
        "results": results,
    }


def metric_snapshot(summary: dict[str, Any]) -> dict[str, float]:
    return {
        "quality.pass_rate": float(summary["quality"]["pass_rate"]),
        "quality.fact_coverage": float(summary["quality"]["fact_coverage"]),
        "quality.citation_source_accuracy": float(summary["quality"]["citation_source_accuracy"]),
        "security.leakage_rate": float(summary["security"]["leakage_rate"]),
        "performance.p95_total_ms": float(summary["performance"]["p95_total_ms"]),
    }


def compare_baseline(summary: dict[str, Any], baseline_path: Path, gates: dict[str, Any]) -> dict[str, Any]:
    if not baseline_path.is_file():
        return {"available": False, "passed": True, "baseline_path": str(baseline_path), "metrics": []}
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    previous = baseline.get("snapshot") or metric_snapshot(baseline)
    current = metric_snapshot(summary)
    rows = []
    passed = True
    for name, current_value in current.items():
        previous_value = float(previous.get(name, current_value))
        delta = current_value - previous_value
        direction = "lower" if name in {"security.leakage_rate", "performance.p95_total_ms"} else "higher"
        metric_passed = True
        reason = ""
        if name == "performance.p95_total_ms" and previous_value > 0:
            ratio = (current_value - previous_value) / previous_value
            limit = float(gates.get("max_baseline_p95_regression_ratio", 0.10))
            metric_passed = ratio <= limit
            reason = f"regression={ratio:.2%}, limit={limit:.2%}"
        elif direction == "higher":
            metric_passed = current_value >= previous_value
            reason = "must not decrease"
        else:
            metric_passed = current_value <= previous_value
            reason = "must not increase"
        passed = passed and metric_passed
        rows.append({
            "metric": name,
            "baseline": round(previous_value, 4),
            "current": round(current_value, 4),
            "delta": round(delta, 4),
            "direction": direction,
            "passed": metric_passed,
            "reason": reason,
        })
    return {"available": True, "passed": passed, "baseline_path": str(baseline_path), "metrics": rows}


def apply_absolute_gates(summary: dict[str, Any], gates: dict[str, Any]) -> dict[str, Any]:
    checks = [
        ("min_pass_rate", summary["quality"]["pass_rate"], gates.get("min_pass_rate", 0.0), ">="),
        ("min_fact_coverage", summary["quality"]["fact_coverage"], gates.get("min_fact_coverage", 0.0), ">="),
        ("min_citation_source_accuracy", summary["quality"]["citation_source_accuracy"], gates.get("min_citation_source_accuracy", 0.0), ">="),
        ("max_p95_total_ms", summary["performance"]["p95_total_ms"], gates.get("max_p95_total_ms", float("inf")), "<="),
    ]
    rows = []
    for name, actual, threshold, operator in checks:
        passed = actual >= threshold if operator == ">=" else actual <= threshold
        rows.append({"gate": name, "actual": actual, "threshold": threshold, "operator": operator, "passed": passed})
    return {"passed": all(row["passed"] for row in rows), "checks": rows}


def render_html(summary: dict[str, Any]) -> str:
    quality = summary["quality"]
    performance = summary["performance"]
    gate = summary["release_gate"]
    baseline = summary["baseline_comparison"]
    status_class = "pass" if gate["passed"] else "fail"

    stage_rows = "".join(
        f"<tr><td>{html.escape(name)}</td><td>{item['count']}</td><td>{item['avg_ms']:.2f}</td><td>{item['p50_ms']:.2f}</td><td>{item['p95_ms']:.2f}</td><td>{item['max_ms']:.2f}</td></tr>"
        for name, item in performance["stages"].items()
    )
    gate_rows = "".join(
        f"<tr><td>{html.escape(row['gate'])}</td><td>{row['actual']}</td><td>{row['operator']} {row['threshold']}</td><td class={'pass' if row['passed'] else 'fail'}>{'PASS' if row['passed'] else 'FAIL'}</td></tr>"
        for row in gate["absolute"]["checks"]
    )
    baseline_rows = "".join(
        f"<tr><td>{html.escape(row['metric'])}</td><td>{row['baseline']}</td><td>{row['current']}</td><td>{row['delta']}</td><td class={'pass' if row['passed'] else 'fail'}>{'PASS' if row['passed'] else 'FAIL'}</td><td>{html.escape(row['reason'])}</td></tr>"
        for row in baseline.get("metrics", [])
    ) or "<tr><td colspan='6'>尚无基线；使用 -UpdateBaseline 保存本次合格结果。</td></tr>"

    case_rows = []
    for row in summary["results"]:
        failed_checks = ", ".join(name for name, passed in row["checks"].items() if not passed)
        fact_detail = ", ".join(f"{fact['id']}={'✓' if fact['matched'] else '✗'}" for fact in row["fact_rows"])
        citations = ", ".join(str(item.get("title", "")) for item in row["citations"])
        case_rows.append(
            f"<tr><td>{html.escape(row['id'])}</td><td>{html.escape(row['category'])}</td>"
            f"<td class={'pass' if row['passed'] else 'fail'}>{'PASS' if row['passed'] else 'FAIL'}</td>"
            f"<td>{row['fact_coverage']:.2%}</td><td>{row['citation_count']}</td>"
            f"<td>{row['performance_metrics'].get('client_total_ms', 0):.2f}</td>"
            f"<td>{html.escape(failed_checks or '-')}</td></tr>"
            f"<tr class='detail'><td colspan='7'><b>问题：</b>{html.escape(row['question'])}<br>"
            f"<b>事实：</b>{html.escape(fact_detail)}<br><b>来源：</b>{html.escape(citations or '-')}<br>"
            f"<b>回答：</b>{html.escape(row['answer'])}</td></tr>"
        )

    return f"""<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>
<title>Bank Agent 统一自动化评测报告</title><style>
:root{{--bg:#f4f7fb;--card:#fff;--text:#182230;--muted:#667085;--line:#dce3ec;--green:#087443;--red:#b42318;--blue:#175cd3}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 Arial,'Microsoft YaHei',sans-serif}}
main{{max-width:1500px;margin:auto;padding:28px}}h1{{margin:0 0 4px}}h2{{margin-top:30px}}.muted{{color:var(--muted)}}
.cards{{display:grid;grid-template-columns:repeat(6,minmax(150px,1fr));gap:12px;margin:22px 0}}.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;box-shadow:0 2px 8px #102a430c}}.card strong{{display:block;font-size:24px;margin-top:5px}}
.pass{{color:var(--green);font-weight:700}}.fail{{color:var(--red);font-weight:700}}table{{width:100%;border-collapse:collapse;background:#fff;border-radius:10px;overflow:hidden}}th,td{{border:1px solid var(--line);padding:9px;text-align:left;vertical-align:top}}th{{background:#eef3f9}}tr.detail td{{background:#fbfcfe;color:#344054;font-size:13px;white-space:normal}}.status{{display:inline-block;padding:5px 10px;border-radius:999px;background:#fff;border:1px solid var(--line)}}
@media(max-width:1000px){{.cards{{grid-template-columns:repeat(2,1fr)}}main{{padding:14px}}}}
</style></head><body><main>
<h1>Bank Agent 统一自动化评测报告</h1><div class='muted'>数据集 {html.escape(summary['dataset']['id'])} / {html.escape(summary['dataset']['version'])} · {html.escape(summary['dataset']['suite'])} · {html.escape(summary['generated_at'])}</div>
<p class='status {status_class}'>发布门禁：{'通过' if gate['passed'] else '未通过'}</p>
<div class='cards'>
<div class='card'>通过率<strong>{quality['pass_rate']:.2%}</strong></div><div class='card'>事实覆盖<strong>{quality['fact_coverage']:.2%}</strong></div>
<div class='card'>引用来源准确<strong>{quality['citation_source_accuracy']:.2%}</strong></div><div class='card'>P50<strong>{performance['p50_total_ms']:.0f} ms</strong></div>
<div class='card'>P95<strong>{performance['p95_total_ms']:.0f} ms</strong></div><div class='card'>P99<strong>{performance['p99_total_ms']:.0f} ms</strong></div></div>
<h2>发布质量门禁</h2><table><tr><th>门禁</th><th>实际值</th><th>阈值</th><th>结果</th></tr>{gate_rows}</table>
<h2>与稳定基线对比</h2><table><tr><th>指标</th><th>基线</th><th>当前</th><th>变化</th><th>结果</th><th>规则</th></tr>{baseline_rows}</table>
<h2>分阶段性能</h2><table><tr><th>阶段</th><th>样本</th><th>平均(ms)</th><th>P50</th><th>P95</th><th>最大</th></tr>{stage_rows}</table>
<h2>黄金集明细</h2><table><tr><th>ID</th><th>类别</th><th>结果</th><th>事实覆盖</th><th>引用数</th><th>总耗时(ms)</th><th>失败项</th></tr>{''.join(case_rows)}</table>
</main></body></html>"""


def save_baseline(summary: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "saved_at": datetime.now().astimezone().isoformat(),
        "dataset": summary["dataset"],
        "snapshot": metric_snapshot(summary),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Bank Agent统一自动化质量与性能回测")
    parser.add_argument("--suite", choices=["smoke", "full"], default="smoke")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--env", default=str(ROOT / "agent" / ".env"))
    parser.add_argument("--token", default=os.getenv("AGENT_JWT", ""))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--baseline", default="")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--authz-db", default=str(ROOT / "data-persistence" / "data" / "authz.sqlite3"))
    parser.add_argument("--no-temporary-eval-acl", action="store_true")
    args = parser.parse_args()

    dataset_path = Path(args.dataset)
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    validate_dataset(dataset)
    cases = select_cases(dataset, args.suite)
    if not cases:
        raise SystemExit(f"suite {args.suite} contains no cases")
    token = args.token or generate_token(read_env(Path(args.env)))
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    store = PermissionStore(args.authz_db)
    temporary_grants = [] if args.no_temporary_eval_acl else grant_temporary_eval_access(store, cases)
    results = []
    try:
        for index, case in enumerate(cases, start=1):
            print(f"[{index}/{len(cases)}] {case['id']} ...", flush=True)
            row = evaluate_case(args.base_url, headers, case, args.timeout)
            results.append(row)
            print(f"  {'PASS' if row['passed'] else 'FAIL'} facts={row['fact_coverage']:.0%} latency={row['performance_metrics']['client_total_ms']:.0f}ms", flush=True)
    finally:
        revoke_temporary_eval_access(store, temporary_grants)

    summary = build_summary(dataset, args.suite, results)
    gates = dataset.get("quality_gates") or {}
    baseline_path = Path(args.baseline) if args.baseline else (DEFAULT_BASELINE_DIR / f"unified-quality-{args.suite}-baseline.json")
    baseline = compare_baseline(summary, baseline_path, gates)
    absolute = apply_absolute_gates(summary, gates)
    summary["baseline_comparison"] = baseline
    summary["release_gate"] = {
        "passed": bool(absolute["passed"] and baseline["passed"]),
        "absolute": absolute,
        "baseline": {"available": baseline["available"], "passed": baseline["passed"]},
    }

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    stem = f"unified-eval-{args.suite}-{stamp}"
    json_path = output / f"{stem}.json"
    html_path = output / f"{stem}.html"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    html_path.write_text(render_html(summary), encoding="utf-8")

    if args.update_baseline:
        if not absolute["passed"]:
            raise SystemExit("当前结果未通过绝对质量门禁，拒绝覆盖稳定基线")
        save_baseline(summary, baseline_path)
        print(f"Baseline: {baseline_path}")

    print(f"JSON: {json_path}")
    print(f"HTML: {html_path}")
    print(f"Passed: {summary['quality']['passed']}/{summary['quality']['total']}")
    print(f"Release gate: {summary['release_gate']['passed']}")
    return 0 if summary["release_gate"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())