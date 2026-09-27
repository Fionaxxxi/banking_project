from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import html
import json
import os
import statistics
import time
import uuid
from datetime import datetime
from pathlib import Path

import requests


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def enc(value: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).rstrip(b"=").decode()


def token(env: dict[str, str], subject: str, tenant: str, admin: bool = False) -> str:
    now = int(time.time())
    head = enc({"alg": "HS256", "typ": "JWT"})
    body = enc({"sub": subject, "tenant_id": tenant, "roles": ["admin"] if admin else ["analyst"],
                "permissions": ["*"] if admin else ["read", "search", "research"], "policy_version": "v1",
                "iss": env["JWT_ISSUER"], "aud": env["JWT_AUDIENCE"], "iat": now, "exp": now + 3600})
    unsigned = f"{head}.{body}"
    sig = base64.urlsafe_b64encode(hmac.new(env["JWT_SECRET"].encode(), unsigned.encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    return f"{unsigned}.{sig}"


class Evaluation:
    def __init__(self):
        self.rows: list[dict] = []

    def check(self, section: str, name: str, function):
        started = time.perf_counter()
        try:
            detail, metrics = function()
            passed = True
        except Exception as exc:
            detail, metrics, passed = str(exc), {}, False
        self.rows.append({"section": section, "name": name, "passed": passed,
                          "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                          "detail": detail, **metrics})


def must_status(response: requests.Response, expected: int):
    if response.status_code != expected:
        raise AssertionError(f"HTTP {response.status_code}, expected {expected}: {response.text[:500]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="生产联调、在线问答与权限隔离综合验收")
    parser.add_argument("--agent", default="http://localhost:8000")
    parser.add_argument("--web", default="http://localhost:3000")
    parser.add_argument("--env", default="agent/.env")
    parser.add_argument("--output", default="deploy/test-reports")
    parser.add_argument("--skip-chat", action="store_true")
    args = parser.parse_args()
    env = read_env(Path(args.env))
    required = ["JWT_SECRET", "JWT_ISSUER", "JWT_AUDIENCE"]
    missing = [key for key in required if not env.get(key)]
    if missing:
        raise SystemExit(f"Missing settings: {', '.join(missing)}")

    run_id = uuid.uuid4().hex[:10]
    tenant = f"e2e-{run_id}"
    admin_headers = {"Authorization": f"Bearer {token(env, 'e2e-admin', tenant, True)}"}
    user_a_headers = {"Authorization": f"Bearer {token(env, 'e2e-user-a', tenant)}"}
    user_b_headers = {"Authorization": f"Bearer {token(env, 'e2e-user-b', tenant)}"}
    # Online QA/Research uses the seeded default knowledge tenant. Permission
    # isolation fixtures remain in the unique tenant above and cannot leak.
    qa_tenant = "default"
    default_headers = {"Authorization": f"Bearer {token(env, 'e2e-analyst', qa_tenant)}"}
    qa_admin_headers = {"Authorization": f"Bearer {token(env, 'e2e-research-admin', qa_tenant, True)}"}
    evaluation = Evaluation()

    evaluation.check("生产联调", "Agent 健康与检索就绪", lambda: health_check(args.agent))
    evaluation.check("生产联调", "Web 首页与会话服务", lambda: web_check(args.web))
    evaluation.check("认证安全", "无 JWT 请求被拒绝", lambda: expected_status(requests.get(f"{args.agent}/api/tools", timeout=10), 401))
    evaluation.check("认证安全", "伪造 JWT 请求被拒绝", lambda: expected_status(requests.get(f"{args.agent}/api/tools", headers={"Authorization": "Bearer invalid"}, timeout=10), 401))
    evaluation.check("认证安全", "普通用户可访问工具目录", lambda: expected_status(requests.get(f"{args.agent}/api/tools", headers=default_headers, timeout=15), 200))
    evaluation.check("权限隔离", "普通用户不可访问管理接口", lambda: expected_status(requests.get(f"{args.agent}/api/admin/users", headers=user_a_headers, timeout=10), 403))

    def setup_acl():
        for payload in [
            {"department_id": "dept-a", "name": "Department A"},
            {"department_id": "dept-b", "name": "Department B"},
        ]:
            must_status(requests.post(f"{args.agent}/api/admin/departments", headers=admin_headers, json=payload, timeout=10), 200)
        for payload in [
            {"user_id": "e2e-user-a", "name": "User A", "department_id": "dept-a", "active": True},
            {"user_id": "e2e-user-b", "name": "User B", "department_id": "dept-b", "active": True},
        ]:
            must_status(requests.post(f"{args.agent}/api/admin/users", headers=admin_headers, json=payload, timeout=10), 200)
        docs = [
            {"doc_id": "doc-all", "tenant_id": tenant, "title": "All", "visibility": "all", "subject_ids": []},
            {"doc_id": "doc-user-a", "tenant_id": tenant, "title": "User A", "visibility": "users", "subject_ids": ["e2e-user-a"]},
            {"doc_id": "doc-dept-a", "tenant_id": tenant, "title": "Dept A", "visibility": "departments", "subject_ids": ["dept-a"]},
            {"doc_id": "doc-user-b", "tenant_id": tenant, "title": "User B", "visibility": "users", "subject_ids": ["e2e-user-b"]},
        ]
        for payload in docs:
            must_status(requests.post(f"{args.agent}/api/admin/documents/acl", headers=admin_headers, json=payload, timeout=10), 200)
        return "ACL fixtures created in isolated tenant", {"tenant": tenant}
    evaluation.check("权限隔离", "管理员创建用户、部门与文件 ACL", setup_acl)
    evaluation.check("运行治理", "Deep Research 队列、Worker 与租户调度指标", lambda: research_runtime_check(args.agent, admin_headers))

    def verify_acl(headers, expected):
        response = requests.get(f"{args.agent}/api/access/documents", headers=headers, timeout=10)
        must_status(response, 200)
        actual = set(response.json()["doc_ids"])
        if actual != set(expected):
            raise AssertionError(f"actual={sorted(actual)}, expected={sorted(expected)}")
        return f"accessible={sorted(actual)}", {"accessible_doc_count": len(actual)}
    evaluation.check("权限隔离", "用户 A 获得本人、部门和全员文件", lambda: verify_acl(user_a_headers, ["doc-all", "doc-user-a", "doc-dept-a"]))
    evaluation.check("权限隔离", "用户 B 无法看到用户 A 与部门 A 文件", lambda: verify_acl(user_b_headers, ["doc-all", "doc-user-b"]))
    evaluation.check("附件知识库", "用户上传附件并自动写入本人 ACL", lambda: upload_check(args.agent, user_a_headers))
    evaluation.check("Deep Research", "异步任务、事件、证据与四格式导出", lambda: research_job_check(args.agent, qa_admin_headers))

    if not args.skip_chat:
        cases = [
            ("BM25 在线问答", "bm25", "API Contract 中 POST /api/chat 的当前阶段是什么？", "chat"),
            ("向量在线问答", "vector", "Query Understanding 组件的主要目的和组成是什么？请给出来源。", "chat"),
            ("混合检索在线问答", "hybrid", "ToolExecutor 如何执行工具调用并返回结果？请引用依据。", "chat"),
            ("Deep Research 主动模式", "hybrid", "研究当前 Agent API Contract 的核心能力、证据与限制。", "deep_research"),
        ]
        for name, mode, query, chat_mode in cases:
            evaluation.check("在线问答", name, lambda m=mode, q=query, cm=chat_mode: chat_check(args.agent, qa_admin_headers, m, q, cm))

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    passed = sum(row["passed"] for row in evaluation.rows)
    latencies = [row["latency_ms"] for row in evaluation.rows]
    summary = {"generated_at": datetime.now().isoformat(), "passed": passed, "total": len(evaluation.rows),
               "pass_rate": round(passed / len(evaluation.rows), 4), "p50_ms": round(statistics.median(latencies), 1),
               "p95_ms": round(sorted(latencies)[max(0, int(len(latencies) * .95) - 1)], 1), "results": evaluation.rows}
    json_path = output / f"production-e2e-{stamp}.json"
    html_path = output / f"production-e2e-{stamp}.html"
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    rows = "".join(f"<tr><td>{html.escape(r['section'])}</td><td>{html.escape(r['name'])}</td><td>{'PASS' if r['passed'] else 'FAIL'}</td><td>{r['latency_ms']}</td><td>{html.escape(str(r['detail']))}</td></tr>" for r in evaluation.rows)
    html_path.write_text(f"<!doctype html><meta charset='utf-8'><title>Production E2E</title><style>body{{font-family:Arial;margin:24px}}table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #ddd;padding:8px}}th{{background:#eef2f7}}</style><h1>生产联调、在线问答与权限隔离验收</h1><p>通过 {passed}/{len(evaluation.rows)}；P50 {summary['p50_ms']} ms；P95 {summary['p95_ms']} ms</p><table><tr><th>领域</th><th>测试</th><th>结果</th><th>耗时(ms)</th><th>详情</th></tr>{rows}</table>", encoding="utf-8")
    print(f"JSON: {json_path}\nHTML: {html_path}\nPassed: {passed}/{len(evaluation.rows)}")
    return 0 if passed == len(evaluation.rows) else 1


def expected_status(response, status):
    must_status(response, status)
    return f"HTTP {status}", {"http_status": status}


def research_runtime_check(base, headers):
    response = requests.get(f"{base}/api/admin/research/runtime", headers=headers, timeout=15)
    must_status(response, 200)
    body = response.json()
    queue = body.get("queue") or {}
    database = body.get("database") or {}
    required = {"queue_depth", "active_workers", "dead_letters", "recommended_workers"}
    if not required.issubset(queue) or "jobs_by_status" not in database:
        raise AssertionError(str(body)[:1000])
    if queue["active_workers"] < 1:
        raise AssertionError("no active research workers")
    return (
        f"queue={queue['queue_depth']}, workers={queue['active_workers']}, target={queue['recommended_workers']}",
        {"queue_depth": queue["queue_depth"], "active_workers": queue["active_workers"], "recommended_workers": queue["recommended_workers"]},
    )


def health_check(base):
    health = requests.get(f"{base}/health", timeout=10)
    ready = requests.get(f"{base}/ready", timeout=15)
    must_status(health, 200); must_status(ready, 200)
    body = ready.json()
    if body.get("status") != "ready": raise AssertionError(str(body))
    return json.dumps(body, ensure_ascii=False), {"retrieval_ready": body.get("retrieval_ready")}


def web_check(base):
    session = requests.Session()
    home = session.get(base, timeout=15)
    api = session.get(f"{base}/api/session", timeout=10)
    must_status(home, 200); must_status(api, 200)
    if "csrf-token" not in session.cookies: raise AssertionError("CSRF cookie missing")
    rejected = session.post(f"{base}/api/chats", json={"input": "E2E CSRF rejection"}, timeout=10)
    must_status(rejected, 403)
    csrf = session.cookies.get("csrf-token")
    created = session.post(
        f"{base}/api/chats",
        headers={"x-csrf-token": csrf},
        json={"input": "E2E production integration"},
        timeout=10,
    )
    must_status(created, 200)
    agent = session.get(f"{base}/api/agent-status", timeout=20)
    must_status(agent, 200)
    body = agent.json()
    if not body.get("connected") or body.get("ready", {}).get("status") != "ready": raise AssertionError(str(body))
    return f"Web renderer, session, CSRF rejection/write and Agent JWT bridge ready; tools={body.get('tool_count')}", {"http_status": 200, "agent_bridge": True, "csrf_enforced": True}


def chat_check(base, headers, retrieval_mode, query, mode):
    started = time.perf_counter()
    response = requests.post(f"{base}/api/chat", headers=headers, json={"query": query, "top_k": 5, "retrieval_mode": retrieval_mode, "mode": mode}, timeout=180)
    first_byte = (time.perf_counter() - started) * 1000
    must_status(response, 200)
    body = response.json()
    answer = body.get("answer") or ""
    if body.get("status") not in {"success", "clarification_required"}: raise AssertionError(str(body)[:1000])
    if mode == "deep_research":
        research_id = body.get("trace_id") or ""
        if not research_id.startswith("research-") or body.get("status") != "clarification_required":
            raise AssertionError("deep research did not create an approval-gated job")
        return (
            f"job={research_id}, status={body.get('status')}, approval gate created"
        ), {
            "first_byte_ms": round(first_byte, 1),
            "research_id": research_id,
            "mode": mode,
            "approval_required": True,
        }
    if len(answer.strip()) < 20: raise AssertionError("answer too short")
    citations = body.get("citations") or []
    retrieval_metrics = body.get("retrieval_metrics")
    if not isinstance(retrieval_metrics, dict) or "hit_rate" not in retrieval_metrics:
        raise AssertionError("retrieval_metrics missing from chat response")
    return (
        f"status={body.get('status')}, answer={len(answer)} chars, "
        f"citations={len(citations)}, hit_rate={retrieval_metrics.get('hit_rate')}"
    ), {
        "first_byte_ms": round(first_byte, 1),
        "answer_length": len(answer),
        "citation_count": len(citations),
        "retrieval_mode": retrieval_mode,
        "mode": mode,
        "hit_rate": retrieval_metrics.get("hit_rate"),
        "source_hits": retrieval_metrics.get("source_hits", {}),
    }


def upload_check(base, headers):
    response = requests.post(
        f"{base}/api/documents/upload",
        headers=headers,
        files={"file": ("e2e-attachment.md", "# 附件验收\n\n专属指标为 2026。", "text/markdown")},
        data={"visibility": "users", "subject_ids": ""}, timeout=180,
    )
    must_status(response, 200)
    body = response.json()
    if body.get("job_id"):
        deadline = time.time() + 180
        job = {}
        while time.time() < deadline:
            job_response = requests.get(f"{base}/api/jobs/{body['job_id']}", headers=headers, timeout=20)
            must_status(job_response, 200)
            job = job_response.json()
            if job.get("status") in {"succeeded", "failed", "cancelled"}:
                break
            time.sleep(.5)
        if job.get("status") != "succeeded":
            raise AssertionError(f"document ingestion did not succeed: {str(job)[:800]}")
        body.update(job.get("result") or {})
    access = requests.get(f"{base}/api/access/documents", headers=headers, timeout=10)
    must_status(access, 200)
    if body.get("doc_id") not in access.json().get("doc_ids", []):
        raise AssertionError("uploaded document missing from user ACL")
    chunk_count = int(body.get("chunk_count", 0))
    if chunk_count < 1:
        raise AssertionError("document ingestion returned no chunks")
    return f"doc_id={body['doc_id']}, chunks={chunk_count}, async_job={body.get('job_id', '')}", {"chunk_count": chunk_count, "asynchronous": bool(body.get("job_id"))}


def research_job_check(base, headers):
    created = requests.post(f"{base}/api/research/jobs", headers=headers, json={"query": "说明 Agent API Contract", "source_scope": ["local"], "require_approval": False}, timeout=90)
    must_status(created, 200)
    job = created.json()
    deadline = time.time() + 180
    while job.get("status") not in {"completed", "failed", "cancelled"} and time.time() < deadline:
        time.sleep(.5)
        response = requests.get(f"{base}/api/research/jobs/{job['research_id']}", headers=headers, timeout=15)
        must_status(response, 200)
        job = response.json()
    if job.get("status") != "completed": raise AssertionError(str(job)[:800])
    events = requests.get(f"{base}/api/research/jobs/{job['research_id']}/events", headers=headers, timeout=15)
    evidence = requests.get(f"{base}/api/research/jobs/{job['research_id']}/evidence", headers=headers, timeout=15)
    must_status(events, 200); must_status(evidence, 200)
    for fmt in ("markdown", "json", "docx", "pdf"):
        must_status(requests.get(f"{base}/api/research/jobs/{job['research_id']}/export", headers=headers, params={"format": fmt}, timeout=30), 200)
    return f"job={job['research_id']}, events={len(events.json()['events'])}, evidence={len(evidence.json())}, exports=4", {"event_count": len(events.json()["events"]), "evidence_count": len(evidence.json()), "export_formats": 4}


if __name__ == "__main__":
    raise SystemExit(main())
