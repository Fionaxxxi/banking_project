from __future__ import annotations

import argparse
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import requests

from production_e2e_eval import read_env, token


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate distributed user-concurrency governance.")
    parser.add_argument("--agent", default="http://localhost:8000")
    parser.add_argument("--env", default="agent/.env")
    parser.add_argument("--output", default="deploy/test-reports")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=240)
    args = parser.parse_args()

    env = read_env(Path(args.env))
    missing = [key for key in ("JWT_SECRET", "JWT_ISSUER", "JWT_AUDIENCE") if not env.get(key)]
    if missing:
        raise SystemExit(f"Missing settings: {', '.join(missing)}")

    run_id = uuid.uuid4().hex[:10]
    auth = {"Authorization": f"Bearer {token(env, f'governance-user-{run_id}', f'governance-{run_id}')}"}

    def request_once(index: int) -> dict:
        started = time.perf_counter()
        response = requests.post(
            f"{args.agent}/api/chat",
            headers=auth,
            json={
                "query": "ECB 2025监管年报中SIs的LCR和NSFR分别是多少？",
                "mode": "chat",
                "retrieval_mode": "hybrid",
                "top_k": 5,
                "session_id": f"governance-{run_id}-{index}",
            },
            timeout=args.timeout,
        )
        try:
            body = response.json()
        except ValueError:
            body = {}
        return {
            "index": index,
            "http_status": response.status_code,
            "reason": body.get("reason", ""),
            "backend": response.headers.get("X-RateLimit-Backend", ""),
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        }

    with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        results = [future.result() for future in as_completed(
            executor.submit(request_once, index) for index in range(args.concurrency)
        )]

    rejected = [row for row in results if row["http_status"] == 429]
    accepted = [row for row in results if row["http_status"] == 200]
    passed = (
        len(rejected) == max(0, args.concurrency - 3)
        and len(accepted) == min(args.concurrency, 3)
        and all(row["reason"] == "user_concurrency_limit" for row in rejected)
        and all(row["backend"] == "redis" for row in results)
    )
    summary = {
        "generated_at": datetime.now().isoformat(),
        "passed": passed,
        "expected_user_concurrency": 3,
        "accepted": len(accepted),
        "rejected": len(rejected),
        "results": sorted(results, key=lambda row: row["index"]),
    }
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"traffic-governance-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"JSON: {path}\nAccepted: {len(accepted)}; Rejected: {len(rejected)}; Passed: {passed}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
