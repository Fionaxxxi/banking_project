from __future__ import annotations

import os
import socket
import time


def dependency_health(timeout_seconds: float = 2.0) -> dict:
    checks: dict[str, dict] = {}

    def record(name: str, fn) -> None:
        started = time.perf_counter()
        try:
            fn()
            checks[name] = {"status": "up", "latency_ms": round((time.perf_counter() - started) * 1000, 1)}
        except Exception as exc:
            checks[name] = {
                "status": "down",
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                "error": exc.__class__.__name__,
            }

    database_url = os.getenv("DATABASE_URL", "")
    if database_url:
        def postgres_check():
            import psycopg
            with psycopg.connect(database_url, connect_timeout=max(1, int(timeout_seconds))) as conn:
                conn.execute("SELECT 1")
        record("postgres", postgres_check)

    redis_url = os.getenv("REDIS_URL", "")
    if redis_url:
        def redis_check():
            import redis
            client = redis.from_url(redis_url, socket_connect_timeout=timeout_seconds, socket_timeout=timeout_seconds)
            try:
                client.ping()
            finally:
                client.close()
        record("redis", redis_check)

    def tcp(host: str, port: int):
        with socket.create_connection((host, port), timeout=timeout_seconds):
            return None

    if os.getenv("MILVUS_HOST"):
        record("milvus", lambda: tcp(os.getenv("MILVUS_HOST", "milvus"), int(os.getenv("MILVUS_PORT", "19530"))))
    object_endpoint = os.getenv("OBJECT_STORAGE_ENDPOINT") or os.getenv("OBJECT_STORE_ENDPOINT", "")
    if object_endpoint:
        endpoint = object_endpoint.replace("http://", "").replace("https://", "").split("/", 1)[0]
        host, _, port = endpoint.partition(":")
        record("object_store", lambda: tcp(host, int(port or "9000")))
    return {
        "status": "ready" if checks and all(item["status"] == "up" for item in checks.values()) else "degraded",
        "components": checks,
    }
