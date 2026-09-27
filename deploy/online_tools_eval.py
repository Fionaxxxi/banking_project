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
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import requests


ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "agent", ROOT / "data-pipeline", ROOT / "data-persistence", ROOT / "toolset"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))


EXPECTED_TOOLS = {
    "search_documents",
    "get_document",
    "search_tables",
    "calculate",
    "compare_evidence",
    "recall_memory",
    "web_research",
    "generate_report",
}


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _enc(value: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).rstrip(b"=").decode()


def jwt_token(env: dict[str, str]) -> str:
    now = int(time.time())
    header = _enc({"alg": "HS256", "typ": "JWT"})
    payload = _enc({
        "sub": "online-tools-eval",
        "tenant_id": "default",
        "roles": ["admin"],
        "permissions": ["*"],
        "policy_version": "v1",
        "iss": env["JWT_ISSUER"],
        "aud": env["JWT_AUDIENCE"],
        "iat": now,
        "exp": now + 3600,
    })
    unsigned = f"{header}.{payload}"
    signature = base64.urlsafe_b64encode(
        hmac.new(env["JWT_SECRET"].encode(), unsigned.encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    return f"{unsigned}.{signature}"


class Evaluation:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def check(self, section: str, name: str, function: Callable[[], tuple[str, dict[str, Any]]]) -> None:
        started = time.perf_counter()
        try:
            detail, metrics = function()
            passed = True
        except Exception as exc:
            detail, metrics, passed = f"{exc.__class__.__name__}: {exc}", {}, False
        self.rows.append({
            "section": section,
            "name": name,
            "passed": passed,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            "detail": detail,
            **metrics,
        })


def must_status(response: requests.Response, expected: int = 200) -> None:
    if response.status_code != expected:
        raise AssertionError(f"HTTP {response.status_code}, expected {expected}: {response.text[:500]}")


def api_ready(base: str) -> tuple[str, dict[str, Any]]:
    health = requests.get(f"{base}/health", timeout=15)
    ready = requests.get(f"{base}/ready", timeout=30)
    must_status(health)
    must_status(ready)
    body = ready.json()
    if body.get("status") != "ready" or not body.get("retrieval_ready"):
        raise AssertionError(body)
    return json.dumps(body, ensure_ascii=False), {"retrieval_ready": True}


def api_catalog(base: str, headers: dict[str, str]) -> tuple[str, dict[str, Any]]:
    response = requests.get(f"{base}/api/tools", headers=headers, timeout=30)
    must_status(response)
    rows = response.json()
    names = {row.get("name") for row in rows}
    if names != EXPECTED_TOOLS:
        raise AssertionError(f"actual={sorted(names)}, expected={sorted(EXPECTED_TOOLS)}")
    for row in rows:
        if not row.get("enabled") or not row.get("description") or row.get("parameters", {}).get("type") != "object":
            raise AssertionError(f"invalid tool metadata: {row}")
    return f"8/8 tools registered: {', '.join(sorted(names))}", {"tool_count": len(names)}


def online_chat(
    base: str,
    headers: dict[str, str],
    query: str,
    expected_any: set[str],
    required_terms: tuple[str, ...],
) -> tuple[str, dict[str, Any]]:
    response = requests.post(
        f"{base}/api/chat",
        headers=headers,
        json={"query": query, "mode": "chat", "retrieval_mode": "hybrid", "top_k": 8},
        timeout=300,
    )
    must_status(response)
    body = response.json()
    if body.get("status") not in {"success", "clarification_required"}:
        raise AssertionError(str(body)[:1000])
    answer = (body.get("answer") or "").strip()
    if len(answer) < 20:
        raise AssertionError("answer too short")
    missing_terms = [term for term in required_terms if term.casefold() not in answer.casefold()]
    if missing_terms:
        raise AssertionError(f"answer missing required facts: {missing_terms}; preview={answer[:500]}")
    metrics = body.get("performance_metrics") or {}
    used = set(metrics.get("tools_used") or [])
    executions = metrics.get("tool_execution") or []
    if expected_any and not used.intersection(expected_any):
        raise AssertionError(f"expected one of {sorted(expected_any)}, tools_used={sorted(used)}")
    failed = [item for item in executions if not item.get("success")]
    if failed:
        raise AssertionError(f"tool execution failed: {failed}")
    citations = body.get("citations") or []
    if not citations:
        raise AssertionError("knowledge answer has no citations")
    retrieval = body.get("retrieval_metrics") or {}
    return (
        f"status={body.get('status')}; tools={sorted(used)}; citations={len(citations)}; "
        f"answer={len(answer)} chars",
        {
            "tools_used": sorted(used),
            "citation_count": len(citations),
            "answer_length": len(answer),
            "hit_rate": retrieval.get("hit_rate"),
            "agent_total_ms": metrics.get("agent_total_ms"),
            "answer_preview": answer[:500],
        },
    )


def runtime_tools(evaluation: Evaluation) -> None:
    from agent.authz.context import current_access_context
    from agent.authz.models import AccessContext
    from agent.tools import ToolExecutor, ToolRegistryAdapter
    from storage.document_store import list_documents, load_document
    from toolset.tool_layer.registry import ToolRegistry

    registry = ToolRegistry()
    executor = ToolExecutor(
        ToolRegistryAdapter(registry),
        timeout_ms=180_000,
        access_context=AccessContext(
            user_id="online-tools-eval",
            tenant_id="default",
            roles={"admin"},
            permissions={"*"},
            trace_id="online-tools-eval",
        ),
    )
    token = current_access_context.set(executor.access_context)
    try:
        docs = [(doc_id, load_document(doc_id) or {}) for doc_id in list_documents()]
        table_doc = next(
            ((doc_id, doc) for doc_id, doc in docs if any(block.get("block_type") == "table" for block in doc.get("content_blocks") or [])),
            None,
        )
        if not docs:
            raise RuntimeError("no production documents available")
        doc_id, document = table_doc or docs[0]

        cases: list[tuple[str, dict[str, Any], Callable[[Any], None]]] = [
            ("search_documents", {"query": "Basel III LCR NSFR liquidity", "top_k": 5, "mode": "hybrid"}, lambda r: _require(bool(r.evidence), "no retrieval evidence")),
            ("get_document", {"doc_id": doc_id, "max_chars": 1200}, lambda r: _require(bool((r.data or {}).get("content")), "document content missing")),
            ("search_tables", {"query": "Basel III leverage ratio 2019", "metrics": ["Leverage ratio"], "years": [2019], "top_k": 5}, lambda r: _require((r.data or {}).get("count", 0) > 0, "no table result")),
            ("calculate", {"expression": "(lcr - requirement) / requirement * 100", "variables": {"lcr": 157, "requirement": 100}, "precision": 2, "unit": "%"}, lambda r: _require((r.data or {}).get("value") == 57.0, "incorrect calculation")),
            ("compare_evidence", {"entities": ["BIS", "ECB"], "dimensions": ["LCR", "NSFR"], "evidence": [{"entity": "ECB", "dimension": "LCR", "value": "157%", "evidence_id": "e1"}, {"entity": "ECB", "dimension": "NSFR", "value": "126%", "evidence_id": "e2"}]}, lambda r: _require(len((r.data or {}).get("missing", [])) == 2, "missing-value detection failed")),
            ("recall_memory", {"query": "金融指标偏好", "top_k": 5}, lambda r: _require((r.data or {}).get("namespace", {}).get("user_id") == "online-tools-eval", "memory namespace leaked")),
            ("web_research", {"query": "Basel III official monitoring report", "allowed_domains": ["bis.org"], "max_results": 3}, lambda r: _require((r.data or {}).get("status") in {"success", "not_configured"}, "invalid web fallback")),
            ("generate_report", {"title": "流动性指标验收报告", "sections": ["结论"], "evidence": [{"section": "结论", "evidence_id": "e1", "content": "ECB LCR 为 157%。"}], "format": "markdown"}, lambda r: _require((r.data or {}).get("requires_final_approval") is True, "approval marker missing")),
        ]

        for index, (name, arguments, validator) in enumerate(cases, 1):
            def execute(tool_name=name, args=arguments, check=validator, call_index=index):
                result = executor.execute(
                    tool_call_id=f"online-{call_index}",
                    tool_name=tool_name,
                    arguments=args,
                    trace_id="online-tools-eval",
                )
                if not result.success:
                    raise AssertionError(f"{result.error_code}: {result.error_message}")
                check(result)
                evidence_count = len(result.evidence)
                data_keys = sorted((result.data or {}).keys())
                return f"success; evidence={evidence_count}; data_keys={data_keys}", {"tool": tool_name, "evidence_count": evidence_count, "tool_elapsed_ms": result.elapsed_ms}
            evaluation.check("生产工具运行时", name, execute)
    finally:
        current_access_context.reset(token)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def write_report(evaluation: Evaluation, output: Path) -> tuple[Path, Path, dict[str, Any]]:
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    passed = sum(row["passed"] for row in evaluation.rows)
    latencies = [row["latency_ms"] for row in evaluation.rows]
    summary = {
        "generated_at": datetime.now().isoformat(),
        "passed": passed,
        "total": len(evaluation.rows),
        "pass_rate": round(passed / len(evaluation.rows), 4),
        "p50_ms": round(statistics.median(latencies), 1),
        "p95_ms": round(sorted(latencies)[max(0, int(len(latencies) * 0.95) - 1)], 1),
        "results": evaluation.rows,
    }
    json_path = output / f"online-tools-{stamp}.json"
    html_path = output / f"online-tools-{stamp}.html"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    rows = "".join(
        f"<tr><td>{html.escape(row['section'])}</td><td>{html.escape(row['name'])}</td>"
        f"<td>{'PASS' if row['passed'] else 'FAIL'}</td><td>{row['latency_ms']}</td>"
        f"<td>{html.escape(str(row['detail']))}</td></tr>"
        for row in evaluation.rows
    )
    html_path.write_text(
        "<!doctype html><meta charset='utf-8'><title>Online Tools Eval</title>"
        "<style>body{font-family:Arial;margin:24px}table{border-collapse:collapse;width:100%}"
        "th,td{border:1px solid #ddd;padding:8px}th{background:#eef2f7}</style>"
        f"<h1>八工具真实在线验收</h1><p>通过 {passed}/{len(evaluation.rows)}；P50 {summary['p50_ms']} ms；P95 {summary['p95_ms']} ms</p>"
        f"<table><tr><th>范围</th><th>测试</th><th>结果</th><th>耗时(ms)</th><th>详情</th></tr>{rows}</table>",
        encoding="utf-8",
    )
    return json_path, html_path, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="八工具生产运行时与真实在线 Agent Loop 综合验收")
    parser.add_argument("--agent", default="http://localhost:8000")
    parser.add_argument("--env", default="agent/.env")
    parser.add_argument("--output", default="deploy/test-reports")
    parser.add_argument("--runtime-only", action="store_true")
    parser.add_argument("--http-only", action="store_true")
    parser.add_argument("--case", choices=("all", "nsfr", "table", "compare"), default="all")
    args = parser.parse_args()
    evaluation = Evaluation()

    if not args.http_only:
        runtime_tools(evaluation)

    if not args.runtime_only:
        env = read_env(Path(args.env))
        missing = [key for key in ("JWT_SECRET", "JWT_ISSUER", "JWT_AUDIENCE") if not env.get(key)]
        if missing:
            raise SystemExit(f"Missing settings: {', '.join(missing)}")
        headers = {"Authorization": f"Bearer {jwt_token(env)}"}
        evaluation.check("在线接口", "健康与检索就绪", lambda: api_ready(args.agent))
        evaluation.check("在线接口", "八工具目录与 JSON Schema", lambda: api_catalog(args.agent, headers))
        if args.case in {"all", "nsfr"}:
            evaluation.check(
                "真实 Agent Loop",
                "金融知识检索、引用与工具轨迹",
                lambda: online_chat(args.agent, headers, "根据知识库说明 Basel III 为什么要求 NSFR 关注一年期稳定资金，并引用来源。", {"search_documents", "get_document"}, ("一年", "稳定资金")),
            )
        if args.case in {"all", "table"}:
            evaluation.check(
                "真实 Agent Loop",
                "表格指标检索与计算链路",
                lambda: online_chat(args.agent, headers, "优先从知识库表格查找 ECB 重要机构的 LCR 和 NSFR；如果表格没有直接证据，就继续检索年报正文。最后计算 LCR 比 100%监管要求高出百分之多少。", {"search_tables", "calculate", "search_documents"}, ("157", "126", "57")),
            )
        if args.case in {"all", "compare"}:
            evaluation.check(
                "真实 Agent Loop",
                "跨文档对比与缺失信息处理",
                lambda: online_chat(args.agent, headers, "对比 BIS Basel III 监测报告和 ECB 2025 监管年报中的 LCR、NSFR；没有证据的字段明确标为缺失。", {"compare_evidence", "search_documents"}, ("BIS", "ECB", "LCR", "NSFR")),
            )

    json_path, html_path, summary = write_report(evaluation, Path(args.output))
    print(f"JSON: {json_path}\nHTML: {html_path}\nPassed: {summary['passed']}/{summary['total']}")
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
