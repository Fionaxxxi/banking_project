from __future__ import annotations

import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from agent.logger.logger import get_logger
from agent.trace.trace_id import clear_trace_id, generate_trace_id, set_trace_id

from .metrics import metrics
from .tracing import request_span

logger = get_logger(__name__)


def error_body(code: str, message: str, request_id: str, *, details=None, retryable: bool = False) -> dict:
    return {
        "code": code,
        "message": message,
        "detail": message,
        "request_id": request_id,
        "details": details,
        "retryable": retryable,
    }


class ObservabilityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = (request.headers.get("x-request-id") or request.headers.get("x-trace-id") or generate_trace_id())[:128]
        request.state.request_id = request_id
        set_trace_id(request_id)
        started = time.perf_counter()
        try:
            with request_span(f"{request.method} {request.url.path}") as span:
                try:
                    if hasattr(span, "set_attribute"):
                        span.set_attribute("http.request.method", request.method)
                        span.set_attribute("url.path", request.url.path)
                        span.set_attribute("bank_agent.request_id", request_id)
                    response = await call_next(request)
                except Exception as exc:
                    if hasattr(span, "record_exception"):
                        span.record_exception(exc)
                    logger.exception("Unhandled request failure method=%s path=%s", request.method, request.url.path)
                    response = JSONResponse(
                        error_body("internal_error", "服务暂时不可用，请稍后重试", request_id, retryable=True),
                        status_code=500,
                    )
                if hasattr(span, "set_attribute"):
                    span.set_attribute("http.response.status_code", response.status_code)
        finally:
            clear_trace_id()
        route = getattr(request.scope.get("route"), "path", request.url.path)
        metrics.observe_request(request.method, route, response.status_code, time.perf_counter() - started)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Trace-ID"] = request_id
        response.headers["X-API-Version"] = "1"
        return response
