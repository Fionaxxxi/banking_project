# app.py
import sys
from pathlib import Path

agent_dir = Path(__file__).resolve().parent
project_root = agent_dir.parent
for folder in [project_root, project_root / "data-pipeline", project_root / "data-persistence", project_root / "toolset"]:
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware

from agent.api.chat_routes import router as chat_router
from agent.config.settings import settings
from agent.logger.logger import get_logger, setup_logger
from agent.query import HybridIntentRouter
from agent.api.research_routes import router as research_router
from agent.research import get_research_application
from agent.authz.middleware import AccessContextMiddleware
from agent.traffic import TrafficGovernanceMiddleware
from agent.api.admin_routes import router as admin_router
from agent.api.document_routes import router as document_router
from agent.api.job_routes import router as job_router
from agent.api.knowledge_routes import router as knowledge_router
from toolset.tool_layer.registry import ToolRegistry
from agent.observability import ObservabilityMiddleware, prometheus_snapshot
from agent.observability.middleware import error_body
from agent.observability.tracing import configure_tracing


# 初始化日志
setup_logger(level=settings.LOG_LEVEL, log_file=settings.LOG_FILE)
configure_tracing("bank-agent-api")
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    logger.info(f"Starting {settings.APP_NAME}")

    if settings.DATABASE_URL:
        from agent.platform_bootstrap import apply_platform_schema
        await asyncio.to_thread(apply_platform_schema, settings.DATABASE_URL)

    app.state.retrieval_ready = False
    app.state.retrieval_preload_error = ""
    app.state.intent_ready = not settings.HYBRID_INTENT_ROUTER_ENABLED
    app.state.intent_preload_error = ""
    logger.info("Preloading retrieval model weights and dictionary (cold-start prevention)...")
    try:
        # Production ACL is fail-closed, so a startup SearchTool request may
        # return before vectorization. Warm the embedding model explicitly to
        # guarantee that readiness means the vector model is resident too.
        if settings.AUTH_MODE.lower() in {"jwt", "oidc", "production"}:
            from pipeline.embedder import embed_texts
            await asyncio.to_thread(embed_texts, ["企业智能问答助手"])

        registry = ToolRegistry()
        app.state.tool_registry = registry
        search_tool = registry.get_tool("search_documents")
        if search_tool is None:
            raise RuntimeError("search_documents is not registered")
        await asyncio.to_thread(search_tool.warmup)
        from agent.knowledge.runtime import warm_legacy_projections
        await asyncio.to_thread(warm_legacy_projections)

        # Embedding, lexical index and configured reranker are ready above.
        # A real retrieval request is intentionally not executed here: on
        # Docker Desktop bind mounts it can block startup while scanning runtime
        # document metadata. Online retrieval remains fully validated by /ready
        # consumers and the production end-to-end suite.
        app.state.retrieval_ready = True
        logger.info("Retrieval model preloaded successfully!")
    except Exception as e:
        app.state.retrieval_preload_error = str(e) or e.__class__.__name__
        logger.exception("Failed to preload retrieval model")

    if settings.HYBRID_INTENT_ROUTER_ENABLED:
        logger.info("Preloading local intent embedding model (cold-start prevention)...")
        try:
            intent_router = HybridIntentRouter(enabled=True)
            await asyncio.to_thread(intent_router.warmup)
            app.state.intent_ready = True
            logger.info("Intent embedding model preloaded successfully!")
        except Exception as e:
            app.state.intent_preload_error = str(e) or e.__class__.__name__
            logger.exception(
                "Failed to preload intent embedding model; LLM fallback remains available"
            )
    recovered = get_research_application().recover_pending()
    if recovered:
        logger.info("Recovered %s Deep Research jobs from persistent checkpoints", len(recovered))
    async def approval_timeout_scanner():
        while True:
            await asyncio.sleep(settings.RESEARCH_APPROVAL_SCAN_SECONDS)
            changed = get_research_application().scan_approval_timeouts()
            if changed:
                logger.info("Processed %s overdue Deep Research approvals", len(changed))
    scanner = asyncio.create_task(approval_timeout_scanner(), name="research-approval-timeouts")
    try:
        yield
    finally:
        scanner.cancel()
        try:
            await scanner
        except asyncio.CancelledError:
            pass

    logger.info("Shutting down")


app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(TrafficGovernanceMiddleware)
app.add_middleware(AccessContextMiddleware)
app.add_middleware(ObservabilityMiddleware)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    request_id = getattr(request.state, "request_id", "")
    message = str(exc.detail) if not isinstance(exc.detail, dict) else str(exc.detail.get("message", "request_failed"))
    code = message.lower().replace(" ", "_")[:80] or "request_failed"
    return JSONResponse(error_body(code, message, request_id, details=exc.detail if isinstance(exc.detail, dict) else None, retryable=exc.status_code >= 500), status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(error_body("validation_error", "请求参数校验失败", getattr(request.state, "request_id", ""), details=exc.errors()), status_code=422)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/live")
def liveness() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/metrics")
def metrics_endpoint(request: Request):
    expected = settings.METRICS_TOKEN
    supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if expected and supplied != expected:
        raise HTTPException(status_code=401, detail="metrics authentication required")
    return PlainTextResponse(prometheus_snapshot(), media_type="text/plain; version=0.0.4")


@app.get("/ready")
def readiness() -> dict[str, str | bool]:
    """Report whether local retrieval resources completed cold-start loading."""
    retrieval_ready = bool(getattr(app.state, "retrieval_ready", False))
    intent_ready = bool(getattr(app.state, "intent_ready", False))
    ready = retrieval_ready and intent_ready
    details = [
        value
        for value in (
            getattr(app.state, "retrieval_preload_error", ""),
            getattr(app.state, "intent_preload_error", ""),
        )
        if value
    ]
    return {
        "status": "ready" if ready else "degraded",
        "retrieval_ready": retrieval_ready,
        "intent_ready": intent_ready,
        "detail": "; ".join(details),
    }


@app.get("/api/admin/health/dependencies")
def deep_dependency_health():
    from agent.api.admin_routes import require_admin
    from agent.observability.health import dependency_health
    require_admin()
    return dependency_health(settings.DEPENDENCY_HEALTH_TIMEOUT_SECONDS)


app.include_router(chat_router, prefix="/api")
app.include_router(research_router, prefix="/api")
app.include_router(admin_router, prefix="/api")
app.include_router(document_router, prefix="/api")
app.include_router(job_router, prefix="/api")
app.include_router(knowledge_router, prefix="/api")
from agent.api.parse_routes import router as parse_router
app.include_router(parse_router,prefix='/api')
from agent.api.multimodal_routes import router as multimodal_router
app.include_router(multimodal_router,prefix='/api')
from agent.api.wiki_routes import router as wiki_router
app.include_router(wiki_router,prefix='/api')
from agent.api.online_routes import router as online_router
app.include_router(online_router,prefix='/api')

# Versioned contract for new clients; the legacy /api prefix remains available.
app.include_router(chat_router, prefix="/api/v1", include_in_schema=False)
app.include_router(research_router, prefix="/api/v1", include_in_schema=False)
app.include_router(admin_router, prefix="/api/v1", include_in_schema=False)
app.include_router(document_router, prefix="/api/v1", include_in_schema=False)
app.include_router(job_router, prefix="/api/v1", include_in_schema=False)


# 添加直接运行的入口
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG
    )
