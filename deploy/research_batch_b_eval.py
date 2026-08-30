from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import time

import httpx
from dotenv import load_dotenv


def token() -> str:
    load_dotenv("agent/.env")
    secret = os.environ["JWT_SECRET"]
    now = int(time.time())
    payload = {
            "sub": "batch-b-eval",
            "tenant_id": "default",
            "roles": ["admin"],
            "permissions": ["research:approve"],
            "iat": now,
            "exp": now + 900,
            **({"iss": os.environ["JWT_ISSUER"]} if os.getenv("JWT_ISSUER") else {}),
            **({"aud": os.environ["JWT_AUDIENCE"]} if os.getenv("JWT_AUDIENCE") else {}),
        }
    encode = lambda value: base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).decode().rstrip("=")
    head, body = encode({"alg": "HS256", "typ": "JWT"}), encode(payload)
    signature = base64.urlsafe_b64encode(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()).decode().rstrip("=")
    return f"{head}.{body}.{signature}"


def request(client: httpx.Client, method: str, path: str, **kwargs):
    response = client.request(method, path, **kwargs)
    if response.is_error:
        raise RuntimeError(f"{response.status_code} {path}: {response.text}")
    return response.json()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["prepare", "verify"])
    parser.add_argument("--research-id", default="")
    args = parser.parse_args()
    with httpx.Client(base_url="http://127.0.0.1:8000/api", headers={"Authorization": f"Bearer {token()}"}, timeout=30, trust_env=False) as client:
        if args.phase == "prepare":
            job = request(client, "POST", "/research/jobs", json={
                "query": "LCR 定义;NSFR 定义", "source_scope": ["local"], "require_approval": True,
            })
            plan = request(client, "PATCH", f"/research/jobs/{job['research_id']}/plan", json={
                "expected_version": job["plan"]["version"], "max_total_searches": 3, "max_parallel_tasks": 1,
            })
            request(client, "POST", f"/research/jobs/{job['research_id']}/approval/decisions", json={
                "decision": "approve", "expected_version": plan["plan"]["version"],
            })
            deadline = time.time() + 90
            while time.time() < deadline:
                state = request(client, "GET", f"/research/jobs/{job['research_id']}/approval")
                if state["approval_stage"] == "scope_change":
                    assert state["budget_usage"]["consumed_searches"] == 3
                    assert state["pending_change"]["requested_budget"] == 6
                    print(job["research_id"])
                    return
                time.sleep(0.5)
            raise TimeoutError("scope approval was not requested")

        state = request(client, "GET", f"/research/jobs/{args.research_id}/approval")
        assert state["approval_stage"] == "scope_change"
        assert state["budget_usage"]["consumed_searches"] == 3
        request(client, "POST", f"/research/jobs/{args.research_id}/approval/decisions", json={
            "decision": "approve", "expected_version": state["plan"]["version"],
        })
        deadline = time.time() + 90
        while time.time() < deadline:
            state = request(client, "GET", f"/research/jobs/{args.research_id}/approval")
            if state["status"] in {"completed", "failed", "cancelled"}:
                assert state["status"] == "completed", state
                assert state["budget_usage"]["consumed_searches"] == 6
                print(f"PASS {args.research_id} evidence={state['evidence_count']} searches=6")
                return
            time.sleep(0.5)
        raise TimeoutError("resumed research did not complete")


if __name__ == "__main__":
    main()
