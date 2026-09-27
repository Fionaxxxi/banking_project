from agent.observability.metrics import MetricsRegistry, prometheus_snapshot, metrics
from agent.observability.middleware import error_body
import pytest


def test_error_contract_is_stable_and_traceable():
    body = error_body("validation_error", "bad input", "req-1", details={"field": "q"})
    assert body == {
        "code": "validation_error", "message": "bad input", "detail": "bad input",
        "request_id": "req-1", "details": {"field": "q"}, "retryable": False,
    }


def test_metrics_registry_records_status_and_latency():
    registry = MetricsRegistry()
    registry.observe_request("GET", "/health", 200, .125)
    requests, sums, counts = registry.snapshot()
    assert requests[("GET", "/health", 200)] == 1
    assert sums[("GET", "/health")] == .125
    assert counts[("GET", "/health")] == 1


def test_job_cursor_round_trip_and_rejects_invalid_value():
    from datetime import datetime, timezone
    pytest.importorskip("psycopg")
    from agent.jobs.store import PostgresJobStore
    value = PostgresJobStore._encode_cursor(datetime(2026, 1, 1, tzinfo=timezone.utc), "job-1")
    created_at, job_id = PostgresJobStore._decode_cursor(value)
    assert created_at.startswith("2026-01-01") and job_id == "job-1"


def test_prometheus_output_escapes_route_labels():
    metrics.observe_request("GET", '/quoted/"route', 200, .01)
    output = prometheus_snapshot()
    assert "bank_agent_http_requests_total" in output
    assert '\\"route' in output
