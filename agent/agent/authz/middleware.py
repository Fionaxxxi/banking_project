from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from .models import AccessContext
from .jwt import access_context_from_token, JWTValidationError
from agent.config.settings import settings
from .context import current_access_context


class AccessContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method == "OPTIONS" or request.url.path in {"/health", "/live", "/ready", "/metrics", "/docs", "/openapi.json", "/redoc"}:
            return await call_next(request)
        trace_id = request.headers.get("x-trace-id", "") or getattr(request.state, "request_id", "")
        bearer = request.headers.get("authorization", "")
        try:
            if settings.AUTH_MODE.lower() in {"jwt", "oidc", "production"}:
                if not bearer.lower().startswith("bearer "): raise JWTValidationError("missing bearer token")
                context = access_context_from_token(bearer[7:].strip())
                context.trace_id = trace_id
                request.state.access_context = context
                request.state.access_context_token = current_access_context.set(context)
            else:
                context = AccessContext.from_headers(dict(request.headers), trace_id=trace_id)
                request.state.access_context = context
                request.state.access_context_token = current_access_context.set(context)
        except JWTValidationError as exc:
            from starlette.responses import JSONResponse
            request_id = getattr(request.state, "request_id", trace_id)
            return JSONResponse({"code": "authentication_failed", "message": "authentication_failed", "detail": "authentication_failed", "request_id": request_id, "details": {"reason": str(exc)}, "retryable": False}, status_code=401)
        try:
            return await call_next(request)
        finally:
            token = getattr(request.state, "access_context_token", None)
            if token is not None: current_access_context.reset(token)
