from __future__ import annotations

import threading
from collections import defaultdict


class MetricsRegistry:
    """Small dependency-free process metrics registry for API and worker telemetry."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self._latency_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._latency_count: dict[tuple[str, str], int] = defaultdict(int)

    def observe_request(self, method: str, route: str, status: int, seconds: float) -> None:
        key = (method, route, status)
        latency_key = (method, route)
        with self._lock:
            self._requests[key] += 1
            self._latency_sum[latency_key] += max(seconds, 0.0)
            self._latency_count[latency_key] += 1

    def snapshot(self) -> tuple[dict, dict, dict]:
        with self._lock:
            return dict(self._requests), dict(self._latency_sum), dict(self._latency_count)


metrics = MetricsRegistry()


def _label(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def prometheus_snapshot() -> str:
    requests, latency_sum, latency_count = metrics.snapshot()
    lines = [
        "# HELP bank_agent_http_requests_total Total HTTP requests.",
        "# TYPE bank_agent_http_requests_total counter",
    ]
    for (method, route, status), value in sorted(requests.items()):
        lines.append(
            f'bank_agent_http_requests_total{{method="{_label(method)}",route="{_label(route)}",status="{status}"}} {value}'
        )
    lines.extend([
        "# HELP bank_agent_http_request_duration_seconds HTTP request duration.",
        "# TYPE bank_agent_http_request_duration_seconds summary",
    ])
    for (method, route), value in sorted(latency_sum.items()):
        labels = f'method="{_label(method)}",route="{_label(route)}"'
        lines.append(f"bank_agent_http_request_duration_seconds_sum{{{labels}}} {value:.6f}")
        lines.append(f"bank_agent_http_request_duration_seconds_count{{{labels}}} {latency_count[(method, route)]}")
    return "\n".join(lines) + "\n"
