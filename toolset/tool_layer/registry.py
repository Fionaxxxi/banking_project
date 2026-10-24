import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from retrieval.orchestrator import (
    RetrievalOrchestrator,
    RetrievalOrchestratorConfig,
)
from retrieval.reranker import CrossEncoderReranker, EmbeddingReranker
from retrieval.query_rewriter import OpenAICompatibleQueryRewriter, RewriteConfig
from retrieval.query_router import QueryRouter

from .base_tool import BaseTool
from .business_tools import build_business_tools
from .search_tool import SearchTool


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)


@lru_cache(maxsize=4)
def _shared_cross_encoder(model_path: str, manifest_path: str):
    """Share immutable model weights, never request state or document permissions."""
    return CrossEncoderReranker(model_id=model_path, revision=None, asset_manifest=manifest_path) if model_path else CrossEncoderReranker()


def _build_default_search_tool() -> SearchTool:
    rerank_enabled = os.getenv("RERANK_ENABLED", "true").strip().lower()
    rerank_provider = os.getenv("RERANK_PROVIDER", "embedding").strip().lower()
    if rerank_enabled in {"0", "false", "no", "off"}:
        reranker = None
    elif rerank_provider == "cross_encoder":
        model_path = os.getenv("RERANK_MODEL_PATH", "").strip()
        manifest_path = os.getenv("RERANK_MODEL_MANIFEST", "").strip()
        if model_path and not manifest_path:
            raise ValueError("local reranker requires a pinned asset manifest")
        reranker = _shared_cross_encoder(model_path, manifest_path)
    else:
        reranker = EmbeddingReranker()
    rewrite_enabled = os.getenv("QUERY_REWRITE_ENABLED", "false").strip().lower()
    enhanced_retrieval = rewrite_enabled not in {"0", "false", "no", "off"}
    rewrite_timeout_ms = _env_int("QUERY_REWRITE_TIMEOUT_MS", 1200, minimum=1)
    rewrite_max_variants = _env_int(
        "QUERY_REWRITE_MAX_VARIANTS", 2, minimum=0, maximum=2
    )
    deepseek_api_key = os.getenv("DEEPSEEK_API_KEY")
    rewrite_api_base = (
        os.getenv("QUERY_REWRITE_API_BASE")
        or os.getenv("LLM_API_BASE")
        or os.getenv("OPENAI_API_BASE")
        or ("https://api.deepseek.com" if deepseek_api_key else None)
    )
    rewrite_api_key = (
        os.getenv("QUERY_REWRITE_API_KEY")
        or os.getenv("LLM_API_KEY")
        or (
            deepseek_api_key
            if rewrite_api_base
            and rewrite_api_base.rstrip("/") == "https://api.deepseek.com"
            else os.getenv("OPENAI_API_KEY") or deepseek_api_key
        )
    )
    orchestrator = None
    if enhanced_retrieval:
        rewriter = OpenAICompatibleQueryRewriter(
            RewriteConfig(
                api_base=rewrite_api_base,
                api_key=rewrite_api_key,
                model=(
                    os.getenv("QUERY_REWRITE_MODEL")
                    or os.getenv("LLM_MODEL")
                    or ("deepseek-v4-flash" if deepseek_api_key else None)
                ),
                timeout_ms=rewrite_timeout_ms,
                max_variants=rewrite_max_variants,
            )
        )
        orchestrator = RetrievalOrchestrator(
            query_rewriter=rewriter,
            query_router=QueryRouter(),
            config=RetrievalOrchestratorConfig(
                rewrite_timeout_ms=rewrite_timeout_ms,
                rewrite_max_variants=rewrite_max_variants,
                total_budget_ms=2000,
                fusion_candidate_limit=20,
            ),
        )

    return SearchTool(
        documents_dir=os.getenv("RETRIEVAL_DOCUMENTS_DIR"),
        bm25_path=os.getenv("RETRIEVAL_BM25_PATH"),
        collection_name=os.getenv("RETRIEVAL_COLLECTION", "doc_chunks"),
        reranker=reranker,
        rerank_top_n=_env_int("RERANK_TOP_N", 10, minimum=5, maximum=50),
        rerank_modes={"hybrid"},
        rerank_fail_open=os.getenv("RERANK_FAIL_OPEN", "true").lower() not in {"0", "false", "no"},
        retrieval_orchestrator=orchestrator,
        backend_timeout_seconds=_env_int(
            "RETRIEVAL_BACKEND_TIMEOUT_MS", 2000, minimum=1
        )
        / 1000.0,
    )


def _env_int(
    name: str,
    default: int,
    minimum: int,
    maximum: Optional[int] = None,
) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    value = max(minimum, value)
    return min(value, maximum) if maximum is not None else value


class ToolRegistry:
    """Registry class responsible for maintaining and exposing all tools in the toolset layer.

    It provides interfaces to register tools, query tools, list tools, and retrieve
    tool descriptions/schemas.
    """

    def __init__(self, tools: Optional[List[BaseTool]] = None) -> None:
        self._tools: Dict[str, BaseTool] = {}
        if tools is None:
            # Register default tools in the toolset layer
            search_tool = _build_default_search_tool()
            default_tools = [search_tool, *build_business_tools(search_tool)]
            if any(os.getenv(k,'false')=='true' for k in ('KNOWLEDGE_WIKI_ENTERPRISE_ONLINE','KNOWLEDGE_WIKI_PERSONAL_ONLINE')):
                from .wiki_tools import build_wiki_tools
                default_tools.extend(build_wiki_tools(search_tool))
            if os.getenv('KNOWLEDGE_MULTIMODAL_ENABLED','false').lower()=='true':
                from .multimodal_tools import build_multimodal_tools
                default_tools.extend(build_multimodal_tools())
        else:
            default_tools = tools

        for tool in default_tools:
            self.register_tool(tool)

    def register_tool(self, tool: BaseTool) -> None:
        """Registers a new tool instance in the registry."""
        if tool.name in self._tools:raise ValueError('duplicate_tool_name: '+tool.name)
        self._tools[tool.name] = tool

    def get_tool(self, name: str) -> Optional[BaseTool]:
        """Retrieves a registered tool instance by its name.

        Args:
            name: The name of the tool to retrieve.

        Returns:
            The tool instance if found, otherwise None.
        """
        return self._tools.get(name)

    def get_all_tools(self) -> List[BaseTool]:
        """Returns a list of all registered tool instances.

        Returns:
            A list containing all registered tool instances.
        """
        return list(self._tools.values())

    def get_tool_descriptions(self) -> Dict[str, str]:
        """Returns a mapping of registered tool names to their descriptions.

        Returns:
            A dictionary mapping tool name (str) to tool description (str).
        """
        return {name: tool.description for name, tool in self._tools.items()}

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        """Returns the schema representations for all registered tools.

        Returns:
            A list of tool schemas in OpenAI function call representation.
        """
        return [tool.to_openai_schema() for tool in self._tools.values()]


# Default global tool registry instance
default_registry = ToolRegistry()


def get_tools() -> List[BaseTool]:
    """Returns instances of all registered tools from the default registry.

    Provides backward compatibility for callers relying on the legacy tool list format.

    Returns:
        A list of registered tool instances.
    """
    return default_registry.get_all_tools()
