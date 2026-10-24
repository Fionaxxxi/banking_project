import hashlib
import json
import logging
import re
import time
from functools import lru_cache
from threading import Lock
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from retrieval.orchestrator import default_observation
from tool_layer.base_tool import BaseTool


logging.getLogger(__name__).addHandler(logging.NullHandler())

_source_cache_lock = Lock()


@lru_cache(maxsize=32)
def _read_source_projection(path: str, modified_ns: int, size: int):
    with open(path, encoding="utf-8") as stream:
        value = json.load(stream)
    return value if isinstance(value, dict) else {}


@lru_cache(maxsize=2)
def _read_lexical_projection(path: str, modified_ns: int, size: int):
    from retrieval.bm25_index import BM25Index
    return BM25Index.load_from_file(path)


class RetrievalError(Exception):
    """Raised when the retrieval tool cannot complete a search."""
    pass


class RetrievalParameterError(ValueError):
    """Raised when the caller passes invalid retrieval parameters."""
    pass


def _normalize_scores(scores: Iterable[float]) -> List[float]:
    values = []
    for score in scores:
        try:
            values.append(float(score))
        except (TypeError, ValueError):
            values.append(0.0)

    if not values:
        return []

    if all(0.0 <= score <= 1.0 for score in values):
        return values

    mn = min(values)
    mx = max(values)
    if abs(mx - mn) < 1e-12:
        return [1.0 if mx > 0 else 0.0 for _ in values]

    return [(score - mn) / (mx - mn) for score in values]


def _safe_float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _chunk_key(row: Dict) -> tuple:
    return (str(row.get("doc_id")), int(row.get("chunk_index", 0)))


def _matches_filters(item: Dict, filters: Dict, doc_meta: Optional[Dict] = None) -> bool:
    if not filters:
        return True

    doc_id = str(item.get("doc_id", ""))
    doc_ids = filters.get("doc_id") or filters.get("doc_ids")
    if doc_ids is not None:
        if isinstance(doc_ids, str):
            doc_ids = {doc_ids}
        else:
            doc_ids = set(doc_ids)
        if doc_id not in doc_ids:
            return False

    for key in ("space", "doc_type"):
        expected = filters.get(key)
        if expected is None:
            continue
        actual = item.get(key) or (doc_meta.get(key) if doc_meta else None)
        if key == "doc_type":
            metadata = (doc_meta or {}).get("metadata") or {}
            candidates = {str(value).lower().lstrip(".") for value in (actual, metadata.get("source_format"), Path(str(metadata.get("filename", ""))).suffix) if value}
            title = str((doc_meta or {}).get("title", "")).lower()
            form = re.search(r"(?:^|[_\s-])10[-_]?([kq])(?:$|[^a-z])", title)
            if form:
                candidates.update({"10" + form[1], "10-" + form[1]})
            if str(expected).lower().lstrip(".") not in candidates:
                return False
        elif actual != expected:
            return False

    return True


def _hybrid_search(
    vector_rows: list[dict],
    bm25_rows: list[dict],
    top_k: int,
    rrf_k: int = 60,
) -> list[dict]:
    vector_rank = {_chunk_key(row): rank for rank, row in enumerate(vector_rows, start=1)}
    bm25_rank = {_chunk_key(row): rank for rank, row in enumerate(bm25_rows, start=1)}
    vector_scores = {_chunk_key(row): row["vector_score"] for row in vector_rows}
    bm25_scores = {_chunk_key(row): row["bm25_score"] for row in bm25_rows}

    merged = {}
    for row in vector_rows + bm25_rows:
        key = _chunk_key(row)
        if key not in merged:
            merged[key] = dict(row)

        rrf_score = 0.0
        if key in vector_rank:
            rrf_score += 1.0 / (rrf_k + vector_rank[key])
        if key in bm25_rank:
            rrf_score += 1.0 / (rrf_k + bm25_rank[key])

        merged[key]["score"] = rrf_score
        merged[key]["vector_score"] = vector_scores.get(key, 0.0)
        merged[key]["bm25_score"] = bm25_scores.get(key, 0.0)

    rows = list(merged.values())
    rows.sort(key=lambda item: item["score"], reverse=True)

    final_scores = _normalize_scores([row["score"] for row in rows])
    for row, score in zip(rows, final_scores):
        row["score"] = score

    rows.sort(key=lambda item: item["score"], reverse=True)
    return rows[:top_k]


class SearchTool(BaseTool):
    """Agent-facing retrieval tool."""

    VALID_MODES = {"vector", "bm25", "hybrid"}
    def __init__(
        self,
        backend=None,
        documents_dir: Optional[str] = None,
        bm25_path: Optional[str] = None,
        collection_name: str = "doc_chunks",
        logger: Optional[logging.Logger] = None,
        min_score: float = 0.0,
        rrf_k: int = 60,
        reranker=None,
        rerank_top_n: int = 20,
        rerank_modes: Optional[Iterable[str]] = None,
        rerank_fail_open: bool = True,
        retrieval_orchestrator=None,
        backend_timeout_seconds: float = 2.0,
    ):
        self.project_root = Path(__file__).resolve().parent.parent.parent
        self.documents_dir = (
            Path(documents_dir) if documents_dir else
            self.project_root / "data-persistence" / "data" / "documents"
        )
        self.bm25_path = (
            Path(bm25_path) if bm25_path else
            self.project_root / "data-persistence" / "data" / "bm25_index.pkl"
        )
        self.collection_name = collection_name

        self.backend = backend
        self.logger = logger or logging.getLogger(__name__)
        self.latest_results = []
        self.min_score = min_score
        self.rrf_k = rrf_k
        self.reranker = reranker
        self.rerank_top_n = rerank_top_n
        if isinstance(rerank_modes, str):
            rerank_modes = {rerank_modes}
        self.rerank_modes = frozenset(rerank_modes or {"hybrid"})
        self.rerank_fail_open = rerank_fail_open
        self.retrieval_orchestrator = retrieval_orchestrator
        self.backend_timeout_seconds = float(backend_timeout_seconds)

        self._milvus_store = None
        self._bm25_index = None
        self._bm25_fingerprint = None
        self._document_cache = {}

    @property
    def milvus_store(self):
        if self._milvus_store is None:
            from storage.milvus_store import MilvusStore
            self._milvus_store = MilvusStore()
        return self._milvus_store

    @property
    def bm25_index(self):
        from retrieval.bm25_index import BM25Index
        if self.bm25_path.exists():
            stat = self.bm25_path.stat()
            fingerprint = (stat.st_mtime_ns, stat.st_size)
            if self._bm25_index is None or (self._bm25_fingerprint is not None and fingerprint != self._bm25_fingerprint):
                with _source_cache_lock:
                    self._bm25_index = _read_lexical_projection(str(self.bm25_path.resolve()), *fingerprint)
                self._bm25_fingerprint = fingerprint
        elif self._bm25_index is None or self._bm25_fingerprint is not None:
            self._bm25_index = BM25Index()
            self._bm25_fingerprint = None
        return self._bm25_index

    @property
    def name(self) -> str:
        return "search_documents"

    def warmup(self) -> None:
        """Load local immutable resources without querying documents or permissions."""
        if self.backend is None and self.bm25_path.exists():
            _ = self.bm25_index
        warmup = getattr(self.reranker, "warmup", None)
        if callable(warmup):
            warmup()

    @property
    def description(self) -> str:
        return (
            "Search the document database for information matching the query. "
            "Use this tool when you need to answer questions about regulations, "
            "rules, project structures, or work divisions."
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query keywords or question."
                },
                "top_k": {
                    "type": "integer",
                    "description": "Number of document chunks to retrieve (1-20).",
                    "default": 5
                },
                "mode": {
                    "type": "string",
                    "description": "Retrieval mode: 'vector', 'bm25', or 'hybrid'.",
                    "default": "hybrid"
                }
            },
            "required": ["query"]
        }

    def execute(self, **kwargs: Any) -> Any:
        query = kwargs.get("query")
        top_k = kwargs.get("top_k", 5)
        mode = kwargs.get("mode", "hybrid")

        results = self.search(
            query=query,
            top_k=top_k,
            mode=mode,
            min_score=self.min_score,
            topic_doc_ids=getattr(self, "topic_doc_ids", None),
            weight_mode=getattr(self, "weight_mode", "auto"),
            consecutive_no_new_docs_count=getattr(self, "consecutive_no_new_docs_count", 0),
        )
        self.latest_results = results

        if not results:
            return "No relevant documents found."

        blocks = []
        for index, item in enumerate(results, start=1):
            blocks.append(
                f"[{index}] title: {item.get('title')}\n"
                f"doc_id: {item.get('doc_id')}\n"
                f"chunk_id: {item.get('chunk_id')}\n"
                f"content: {item.get('chunk_text')}\n"
                f"score: {item.get('score'):.4f}"
            )
        return "\n\n".join(blocks)


    def search(
        self,
        query: str,
        top_k: int = 5,
        mode: str = "hybrid",
        filters: Optional[Dict] = None,
        min_score: float = 0.0,
        trace_id: Optional[str] = None,
        topic_doc_ids: Optional[List[str]] = None,
        topic_titles: Optional[List[str]] = None,
        weight_mode: str = "auto",
        consecutive_no_new_docs_count: int = 0,
    ) -> List[Dict]:
        import os
        from agent.knowledge.runtime import scoped_search
        scoped=scoped_search(self,query,top_k,mode,filters)
        if scoped is not None:return scoped
        if os.getenv("RETRIEVAL_BACKEND", "").lower() == "bm25" and mode in {"hybrid", "vector"}:
            mode = "bm25"
        self._validate_params(query, top_k, mode, filters, min_score)
        started = time.perf_counter()
        trace = trace_id or "-"
        filters = filters or {}

        try:
            normalized_query = query.strip()
            retrieval_query = self._expand_financial_acronyms(normalized_query)
            filters = self._apply_explicit_source_scope(normalized_query, filters)
            use_reranker = self.reranker is not None and mode in self.rerank_modes
            candidate_limit = (
                self.retrieval_orchestrator.config.fusion_candidate_limit
                if self.retrieval_orchestrator is not None
                else 100
            )
            candidate_k = min(
                candidate_limit,
                max(top_k * 3, self.rerank_top_n) if use_reranker else top_k * 3,
            )
            observation = default_observation(mode)
            if self.retrieval_orchestrator is None:
                raw_results = self._search_internal(
                    retrieval_query, candidate_k, mode, filters
                )
            else:
                raw_results, observation = self.retrieval_orchestrator.search(
                    query=retrieval_query,
                    candidate_k=candidate_k,
                    requested_top_k=top_k,
                    mode=mode,
                    filters=filters,
                    started=started,
                    trace_id=trace,
                    channel_search=self._search_channel,
                )
            results = self._normalize_results(
                raw_results, filters, float(min_score)
            )
            protected_exact: List[Dict] = []
            exact_terms = {term.lower() for term in re.findall(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{1,9}(?![A-Za-z0-9])", normalized_query)}
            if len(exact_terms) >= 2:
                # Match both acronyms and their standard long forms. Official
                # reports often spell out LCR/NSFR instead of repeating them.
                aliases = {
                    "lcr": ("lcr", "liquidity coverage ratio"),
                    "nsfr": ("nsfr", "net stable funding ratio"),
                    "cet1": ("cet1", "common equity tier 1"),
                    "npl": ("npl", "non-performing loan"),
                    "roe": ("roe", "return on equity"),
                }
                protected_exact = [
                    item for item in results
                    if sum(
                        any(alias in str(item.get("chunk_text", "")).lower()
                            for alias in aliases.get(term, (term,)))
                        for term in exact_terms
                    ) >= 2
                ][:2]
            from retrieval.english_analyzer import technical_identifiers
            identifiers = technical_identifiers(normalized_query)
            if identifiers:
                identifier_hits = [item for item in results if identifiers <= technical_identifiers(str(item.get("chunk_text", "")))][:2]
                protected_exact = identifier_hits + protected_exact
            if use_reranker and results:
                results = self._rerank(normalized_query, results, trace)
            version_candidates=self._source_version_candidates(normalized_query,results)
            if version_candidates and self._is_title_metadata_only_query(normalized_query):
                # A rules sheet that merely inherits a curated versioned title
                # cannot support a question about the source-authored title.
                # Keep original version-bearing passages as the evidence set.
                results=version_candidates
                protected_exact=[]
            protected_exact = version_candidates + protected_exact
            from retrieval.financial_metrics import direct_financial_passages, group_statement_passages
            protected_exact = group_statement_passages(normalized_query, results) + self._version_metadata_passages(normalized_query, results) + direct_financial_passages(normalized_query, results) + protected_exact
            if protected_exact:
                merged: List[Dict] = []
                seen = set()
                for item in protected_exact + results:
                    key = (item.get("doc_id"), item.get("chunk_index"), item.get("chunk_id"))
                    if key not in seen:
                        seen.add(key)
                        merged.append(item)
                results = merged

            if results:
                results = self._parent_diversify_and_expand(results, top_k, query=normalized_query)

            if results and (topic_doc_ids or topic_titles):
                results = self._apply_topic_weighting(
                    results=results,
                    top_k=top_k,
                    topic_doc_ids=topic_doc_ids,
                    topic_titles=topic_titles,
                    weight_mode=weight_mode,
                    consecutive_no_new_docs_count=consecutive_no_new_docs_count,
                )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            self._log(
                trace, mode, top_k, 0, latency_ms, [],
                locals().get("observation", default_observation(mode)),
                normalized_query if "normalized_query" in locals() else str(query),
            )
            self.logger.error(
                "[RETRIEVAL_ERROR] trace_id=%s mode=%s error=%s",
                trace,
                mode,
                exc,
            )
            if isinstance(exc, RetrievalParameterError):
                raise
            raise RetrievalError(f"retrieval_error: {exc}") from exc

        latency_ms = int((time.perf_counter() - started) * 1000)
        results = results[:top_k]
        top_scores = [row["score"] for row in results[:5]]
        observation["rerank_used"] = bool(use_reranker and results)
        self._log(
            trace, mode, top_k, len(results), latency_ms, top_scores,
            observation, normalized_query,
        )
        return results

    def _apply_topic_weighting(
        self,
        results: List[Dict],
        top_k: int,
        topic_doc_ids: Optional[List[str]] = None,
        topic_titles: Optional[List[str]] = None,
        weight_mode: str = "auto",
        consecutive_no_new_docs_count: int = 0,
    ) -> List[Dict]:
        import math
        if not results or (not topic_doc_ids and not topic_titles):
            return results[:top_k]

        # Rule 3: consecutive >= 3 no new docs -> fallback boost factor to 1.0
        if consecutive_no_new_docs_count >= 3:
            boost_multiplier = 1.0
        elif weight_mode == "deeper":
            boost_multiplier = 1.5
        elif weight_mode == "wider":
            boost_multiplier = 1.0
        else: # "auto"
            boost_multiplier = 1.2

        # Build normalized lookup sets for SAME DOCUMENT matching
        topic_doc_set = {str(x).strip().lower() for x in (topic_doc_ids or []) if str(x).strip()}
        topic_titles_set = {str(x).strip().lower() for x in (topic_titles or []) if str(x).strip()}

        def is_same_document(item: dict) -> bool:
            item_doc_id = str(item.get("doc_id", "")).strip().lower()
            item_title = str(item.get("title", "")).strip().lower()
            item_source = str(item.get("source_url", "")).strip().lower()

            if item_doc_id in topic_doc_set or item_doc_id in topic_titles_set:
                return True
            if item_title in topic_titles_set or item_title in topic_doc_set:
                return True
            if item_source in topic_doc_set or item_source in topic_titles_set:
                return True

            # Matching by clean filename / title substring for the SAME DOCUMENT
            all_known = topic_doc_set.union(topic_titles_set)
            for target in all_known:
                if target and len(target) >= 3:
                    if target in item_title or item_title in target or target in item_doc_id:
                        return True
            return False

        scored_results = []
        for item in results:
            base_score = float(item.get("score", 0.0))
            is_in_pool = is_same_document(item)
            weighted_score = base_score * boost_multiplier if is_in_pool else base_score
            scored_results.append({
                **item,
                "_weighted_score": weighted_score,
                "_is_in_pool": is_in_pool
            })

        scored_results.sort(key=lambda x: x["_weighted_score"], reverse=True)

        # Rule 2: Force at least 30% of top_k results to be non-pool documents (if available)
        non_pool_quota = max(1, math.ceil(top_k * 0.30)) if len(scored_results) >= top_k else 0
        non_pool_items = [r for r in scored_results if not r["_is_in_pool"]]

        selected_non_pool = non_pool_items[:non_pool_quota]
        selected_non_pool_ids = {r.get("chunk_id") for r in selected_non_pool}

        remaining_candidates = [r for r in scored_results if r.get("chunk_id") not in selected_non_pool_ids]
        needed_remaining = top_k - len(selected_non_pool)
        final_selected = selected_non_pool + remaining_candidates[:needed_remaining]

        final_selected.sort(key=lambda x: x["_weighted_score"], reverse=True)

        clean_results = []
        for item in final_selected:
            res = dict(item)
            res["score"] = res.pop("_weighted_score", res.get("score"))
            res.pop("_is_in_pool", None)
            clean_results.append(res)

        return clean_results[:top_k]


    def _search_channel(
        self,
        query: str,
        top_k: int,
        retriever: str,
        filters: Dict,
    ) -> List[Dict]:
        if self.backend is not None:
            return self.backend.search(
                query, top_k=top_k, mode=retriever, filters=filters
            )
        candidate_limit = max(top_k * 5, 20)
        if retriever == "vector":
            return self._vector_search(query, candidate_limit, filters)[:top_k]
        if retriever == "bm25":
            return self._bm25_search(query, candidate_limit, filters)[:top_k]
        raise RetrievalParameterError(f"invalid_retriever: {retriever}")

    def _rerank(self, query: str, results: List[Dict], trace_id: str) -> List[Dict]:
        try:
            return self.reranker.rerank(query, results, self.rerank_top_n)
        except Exception as exc:
            if not self.rerank_fail_open:
                raise
            self.logger.warning(
                "[RERANK_FALLBACK] trace_id=%s model=%s error=%s",
                trace_id,
                getattr(self.reranker, "model_id", type(self.reranker).__name__),
                exc,
            )
            return results

    def _search_internal(self, query: str, top_k: int, mode: str, filters: Dict) -> List[Dict]:
        from agent.authz.context import current_access_context
        from agent.authz.store import permission_store
        context = current_access_context.get()
        # Only the trusted role claim grants tenant-wide document visibility.
        # Tool permissions such as "*" authorize tool invocation, not data access.
        tenant_admin = "admin" in context.roles
        if tenant_admin:
            allowed = permission_store.allowed_doc_ids_fail_closed(
                context.user_id, context.tenant_id, tenant_admin=True
            )
        else:
            allowed = permission_store.allowed_doc_ids_fail_closed(
                context.user_id, context.tenant_id
            )
        if allowed is not None:
            if not allowed:
                return []
            filters = dict(filters or {})
            requested = filters.get("doc_ids") or filters.get("doc_id")
            requested = {requested} if isinstance(requested, str) else set(requested or allowed)
            filters["doc_ids"] = list(allowed & requested)
            if not filters['doc_ids']:return []
        if self.backend is not None:
            rows = self.backend.search(query, top_k=top_k, mode=mode, filters=filters)
            if allowed is not None:
                rows = [row for row in rows if row.get("doc_id") in allowed]
            return rows

        candidate_limit = max(top_k * 5, 20)
        if mode == "vector":
            return self._vector_search(query, candidate_limit, filters)[:top_k]
        if mode == "bm25":
            return self._bm25_search(query, candidate_limit, filters)[:top_k]

        vector_rows = self._vector_search(query, candidate_limit, filters)
        bm25_rows = self._bm25_search(query, candidate_limit, filters)
        return _hybrid_search(vector_rows, bm25_rows, top_k, self.rrf_k)

    def _vector_search(self, query: str, top_k: int, filters: Dict) -> List[Dict]:
        from pipeline.embedder import embed_texts

        query_vector = embed_texts([query])[0]

        doc_ids_filter = None
        doc_ids = filters.get("doc_id") or filters.get("doc_ids")
        if doc_ids:
            if isinstance(doc_ids, str):
                doc_ids_filter = [doc_ids]
            else:
                doc_ids_filter = list(doc_ids)

        try:
            hits = self.milvus_store.search_similar(
                query_vector=query_vector,
                top_k=top_k,
                doc_ids_filter=doc_ids_filter,
                collection_name=self.collection_name,
                timeout_seconds=self.backend_timeout_seconds,
            )
        except Exception as e:
            self.logger.warning("[VECTOR_SEARCH_FALLBACK] Milvus search failed, falling back to BM25: %s", e)
            return []

        rows = []
        for hit in hits:
            entity = hit.entity
            row = {
                "doc_id": entity.get("doc_id"),
                "chunk_id": entity.get("chunk_id"),
                "chunk_index": entity.get("chunk_index"),
                "chunk_text": entity.get("chunk_text") or entity.get("text") or "",
                "score": hit.distance,
                "vector_score": hit.distance,
                "bm25_score": 0.0,
            }
            meta = self._load_document_meta(str(row["doc_id"])) if any(key in filters for key in ("space", "doc_type")) else None
            if not _matches_filters(row, filters, meta):
                continue
            rows.append(row)

        scores = _normalize_scores([row["vector_score"] for row in rows])
        for row, score in zip(rows, scores):
            row["score"] = score
            row["vector_score"] = score

        return rows

    def _bm25_search(self, query: str, top_k: int, filters: Dict) -> List[Dict]:
        try:
            retrieval_limit = (
                self.bm25_index.chunk_count
                if filters.get("doc_ids") or filters.get("doc_id")
                else top_k
            )
            hits = self.bm25_index.search(query, top_k=retrieval_limit)
        except Exception as e:
            raise RetrievalError(f"bm25_search_failed: {e}") from e

        rows = []
        document_meta_cache: Dict[str, Dict] = {}
        for hit in hits:
            doc_id = hit.get("doc_id")
            chunk_index = hit.get("chunk_index")
            row = {
                "doc_id": doc_id,
                "chunk_id": hit.get("chunk_id"),
                "chunk_index": chunk_index,
                "chunk_text": hit.get("chunk_text", hit.get("text")),
                "score": hit.get("score", 0.0),
                "vector_score": 0.0,
                "bm25_score": hit.get("score", 0.0),
            }

            requested = filters.get("doc_ids") or filters.get("doc_id")
            if requested and str(doc_id) not in ({requested} if isinstance(requested, str) else set(requested)):
                continue
            doc_key = str(doc_id)
            if doc_key not in document_meta_cache:
                document_meta_cache[doc_key] = self._load_document_meta(doc_key)
            doc_meta = document_meta_cache[doc_key]
            if not _matches_filters(row, filters, doc_meta):
                continue
            rows.append(row)
            if len(rows) >= top_k:
                break

        bm25_scores = _normalize_scores([row["bm25_score"] for row in rows])
        for row, score in zip(rows, bm25_scores):
            row["score"] = score
            row["bm25_score"] = score

        return rows

    @staticmethod
    def _is_version_metadata_query(query: str) -> bool:
        if not re.search(r'\b(?:version|edition)\b', query, re.I):
            return False
        if not re.search(r'\b(?:title|cover|workbook|document|report)\b', query, re.I):
            return False
        from retrieval.english_analyzer import technical_identifiers
        if any('_' in term for term in technical_identifiers(query)):
            return False
        return True

    @staticmethod
    def _is_title_metadata_only_query(query: str) -> bool:
        return (SearchTool._is_version_metadata_query(query)
                and bool(re.search(r'\b(?:title|cover)\b',query,re.I))
                and not re.search(r'\b(?:revenue|income|profit|assets|liabilities|cash|capital)\b',query,re.I))

    @staticmethod
    def _version_metadata_passages(query: str, results: List[Dict]) -> List[Dict]:
        """Prefer source-authored version headings over rules mentioning versions."""
        if not SearchTool._is_version_metadata_query(query):return []
        semantic_version = re.compile(r'(?<![\w.])v?\d+\.\d+\.\d+(?![\w.])', re.I)
        return [row for row in results if semantic_version.search(str(row.get('chunk_text', '')))][:2]

    def _source_version_candidates(self,query: str,results: List[Dict]) -> List[Dict]:
        """Read version-bearing original chunks only in already retrieved documents.

        Short workbook title cells can fall outside the top candidate window.
        Curated document titles cannot substitute for the source-authored text.
        Caller ACL and source manifests are applied before this bounded expansion.
        """
        if not self._is_version_metadata_query(query):return []
        candidates=[]
        identities=list(dict.fromkeys(str(row['doc_id']) for row in results if row.get('doc_id')))[:4]
        for did in identities:
            document=self._load_document_meta(did)
            rows=[{'doc_id':did,'chunk_id':chunk.get('chunk_id'),
                   'chunk_index':chunk.get('index',i),'chunk_text':str(chunk.get('text','')),
                   'score':max(float(r.get('score',0)) for r in results if str(r.get('doc_id'))==did)}
                  for i,chunk in enumerate(document.get('chunks') or [])]
            candidates.extend(self._version_metadata_passages(query,rows))
        return self._normalize_results(candidates,{},0.0) if candidates else []

    @staticmethod
    def _expand_financial_acronyms(query: str) -> str:
        """Append standard English terms for common financial acronyms."""
        expansions = {
            "LCR": "liquidity coverage ratio",
            "NSFR": "net stable funding ratio",
            "CET1": "Common Equity Tier 1 capital ratio",
            "NPL": "non-performing loan ratio",
            "ROE": "return on equity",
        }
        found = {
            term
            for term in re.findall(
                r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{1,9}(?![A-Za-z0-9])",
                query,
            )
        }
        additions = [expansions[term] for term in expansions if term in found]
        return " ".join([query, *additions]).strip()

    def _apply_explicit_source_scope(self, query: str, filters: Dict) -> Dict:
        """Restrict retrieval when a user explicitly names a document source.

        Uppercase source names such as ECB are matched against document titles.
        The inferred scope is later intersected with the caller ACL.
        """
        if filters.get("doc_ids") or filters.get("doc_id"):
            return filters
        # Financial filenames often concatenate issuer words. Resolve only
        # names derived from source titles, never benchmark/gold labels.
        compact = lambda value: re.sub(r"[^a-z0-9]", "", re.sub(r"\band\b", "", value.lower()))
        query_words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if w != "and"]
        query_names = {"".join(query_words[i:i+width]) for i in range(len(query_words)) for width in range(1, min(12, len(query_words)-i)+1)}
        named = []
        for path in self.documents_dir.glob("*.json"):
            meta = self._load_document_meta(path.stem)
            title = str(meta.get("title", ""))
            prefix = re.split(r"[_ ](?:19|20)\d{2}", title, maxsplit=1)[0]
            version_prefix=re.split(r'\bv?\d+\.\d+(?:\.\d+)?\b',prefix,maxsplit=1,flags=re.I)[0].strip(' _-')
            if len(re.findall(r'[A-Za-z]+',version_prefix))>=2:
                prefix=version_prefix
            name = compact(prefix)
            if name and (len(name) >= 3 or name == "3m") and name in query_names:
                named.append(path.stem)
        if named:
            scoped = dict(filters)
            scoped["doc_ids"] = named
            return scoped
        acronyms = {
            term.lower()
            for term in re.findall(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]{1,9}(?![A-Za-z0-9])", query)
        }
        if not acronyms:
            return filters
        matches = []
        match_strength = {}
        for path in self.documents_dir.glob("*.json"):
            meta = self._load_document_meta(path.stem)
            title = " ".join(
                str(meta.get(key, ""))
                for key in ("title", "filename", "source", "source_url")
            ).lower()
            explicit_readme_definition = (
                "readme" in query.casefold() and "readme" in title
                and any(re.search(rf"\(\s*{re.escape(term)}\s*\)", str(meta.get("content", ""))[:2000], re.I) for term in acronyms)
            )
            if explicit_readme_definition or any(
                re.search(
                    rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", title
                )
                for term in acronyms
            ):
                matches.append(path.stem)
                match_strength[path.stem] = len(acronyms)+1 if explicit_readme_definition else sum(bool(re.search(rf'(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])',title)) for term in acronyms)
        if not matches:
            return filters
        scoped = dict(filters)
        # A named report qualifier (e.g. ESG in addition to its issuer) must
        # not widen to every report sharing only the issuer acronym.
        strongest=max(match_strength.values())
        scoped["doc_ids"] = [did for did in matches if match_strength[did]==strongest]
        return scoped

    def _validate_params(
        self,
        query: str,
        top_k: int,
        mode: str,
        filters: Optional[Dict],
        min_score: float,
    ) -> None:
        if query is None or not str(query).strip():
            raise RetrievalParameterError("invalid_query: query must not be empty")

        if not isinstance(top_k, int) or not 1 <= top_k <= 20:
            raise RetrievalParameterError("invalid_top_k: top_k must be an integer from 1 to 20")

        if mode not in self.VALID_MODES:
            allowed = ", ".join(sorted(self.VALID_MODES))
            raise RetrievalParameterError(f"invalid_mode: mode must be one of {allowed}")

        if not isinstance(self.rerank_top_n, int) or not 1 <= self.rerank_top_n <= 100:
            raise RetrievalParameterError(
                "invalid_rerank_top_n: rerank_top_n must be an integer from 1 to 100"
            )

        invalid_rerank_modes = self.rerank_modes - self.VALID_MODES
        if invalid_rerank_modes:
            allowed = ", ".join(sorted(self.VALID_MODES))
            raise RetrievalParameterError(
                f"invalid_rerank_modes: rerank modes must be selected from {allowed}"
            )

        if self.backend_timeout_seconds <= 0:
            raise RetrievalParameterError(
                "invalid_backend_timeout: backend timeout must be positive"
            )

        if filters is not None and not isinstance(filters, dict):
            raise RetrievalParameterError("invalid_filters: filters must be a dict or None")

        try:
            float(min_score)
        except (TypeError, ValueError) as exc:
            raise RetrievalParameterError("invalid_min_score: min_score must be numeric") from exc

    def _normalize_results(
        self,
        raw_results: List[Dict],
        filters: Dict,
        min_score: float,
    ) -> List[Dict]:
        if not raw_results:
            return []

        scores = _normalize_scores([item.get("score", 0.0) for item in raw_results])
        normalized: List[Dict] = []

        for item, score in zip(raw_results, scores):
            doc_id = item.get("doc_id")
            chunk_index = item.get("chunk_index")
            chunk_text = item.get("chunk_text", item.get("text", ""))

            if doc_id is None or chunk_index is None:
                raise RetrievalError("retrieval_error: result missing doc_id or chunk_index")

            doc_id = str(doc_id)
            chunk_index = int(chunk_index)

            doc_meta = self._load_document_meta(doc_id)
            if not _matches_filters(item, filters, doc_meta):
                continue

            if float(score) < min_score:
                continue

            title = item.get("title") or doc_meta.get("title") or doc_id
            source_url = item.get("source_url") or doc_meta.get("source_url") or ""

            normalized.append(
                {
                    "doc_id": doc_id,
                    "chunk_id": item.get("chunk_id") or f"{doc_id}::chunk_{chunk_index}",
                    "chunk_index": chunk_index,
                    "chunk_text": str(chunk_text),
                    "title": str(title),
                    "score": float(score),
                    "vector_score": _safe_float(item.get("vector_score")),
                    "bm25_score": _safe_float(item.get("bm25_score")),
                    "source_url": str(source_url),
                    **self._chunk_metadata(doc_meta, chunk_index),
                }
            )

        normalized.sort(key=lambda row: row["score"], reverse=True)
        return normalized

    @staticmethod
    def _chunk_metadata(document: Dict, chunk_index: int) -> Dict:
        chunks = document.get("chunks", []) if isinstance(document, dict) else []
        if not isinstance(chunks, list):
            return {}
        chunk = next((row for row in chunks if int(row.get("index", -1)) == chunk_index), {})
        local_section = ""
        local_range = ""
        # A worksheet can contain several reporting bases under one column
        # header. Recover its nearest preceding section label from original
        # cells, not the opening rows of the whole sheet.
        spans = str(chunk.get("cell_range", "")).split(";")
        match = re.search(r"![A-Z]+(\d+)", spans[-1]) if spans else None
        if match and chunk.get("table_id"):
            start_row = int(match[1])
            block = next((b for b in document.get("content_blocks", []) if b.get("table_id") == chunk["table_id"]), {})
            row_cells = {}
            for cell in block.get("cells", []):
                source = re.search(r"![A-Z]+(\d+)$", str(cell.get("cell_range", "")))
                if source and int(source[1]) <= start_row and str(cell.get("raw_value", "")).strip():
                    row_cells.setdefault(int(source[1]), []).append(cell)
            labels = [(n, cells[0]) for n, cells in row_cells.items() if len(cells) == 1 and re.search(r"[A-Za-z]", str(cells[0].get("raw_value", "")))]
            if labels:
                _, cell = max(labels, key=lambda pair: pair[0])
                local_section, local_range = str(cell["raw_value"]), str(cell["cell_range"])
        return {
            "local_section": local_section,
            "local_section_range": local_range,
            "parent_id": chunk.get("parent_id", ""),
            "section_path": chunk.get("section_path", []),
            "heading": chunk.get("heading", ""),
            "chunk_type": chunk.get("chunk_type", "text"),
            "table_id": chunk.get("table_id", ""),
            "cell_range": chunk.get("cell_range", ""),
            "previous_chunk_id": chunk.get("previous_chunk_id", ""),
            "next_chunk_id": chunk.get("next_chunk_id", ""),
            "parent_text": chunk.get("parent_text", ""),
            "source_cell_range": chunk.get("metadata", {}).get("source_cell_range", ""),
            "page_start": chunk.get("page_start"),
            "page_end": chunk.get("page_end"),
        }

    def _parent_diversify_and_expand(self, results: List[Dict], top_k: int, query: str = "") -> List[Dict]:
        """Limit repeated children per parent and provide bounded parent context."""
        # Identical current-period values may appear under both reporting bases.
        # A constant-currency row cannot establish a requested reported figure.
        # Use the original local section label, not the worksheet opening header
        # that is shared across both sections. Negative/comparison tails do not
        # turn "reported, not constant currency" into a constant-currency query.
        positive = re.split(r"\b(?:rather than|instead of|not|as opposed to)\b", query, maxsplit=1, flags=re.I)[0]
        if re.search(r"\breported\b", positive, re.I) and not re.search(r"\bconstant[ -]+currency\b", positive, re.I):
            results = [row for row in results if not re.search(r"\bconstant[ -]+currency\b", str(row.get("local_section", "")), re.I)]
        selected: List[Dict] = []
        parent_counts: Dict[str, int] = {}
        deferred: List[Dict] = []
        for item in results:
            parent_id = str(item.get("parent_id") or f"{item.get('doc_id')}::legacy")
            if parent_counts.get(parent_id, 0) >= 2:
                deferred.append(item)
                continue
            row = dict(item)
            heading = str(row.get("heading") or "").strip()
            child = str(row.get("chunk_text") or "").strip()
            parent = str(row.get("parent_text") or "").strip()
            context = child
            if row.get("local_section"):
                context = f"Local worksheet section ({row['local_section_range']}): {row['local_section']}\n\n" + context
            if parent and parent != child:
                # Keep the precisely matched child first. Parent context is
                # supplementary and must never displace the evidence itself.
                remaining = max(0, 6000 - len(child) - 48)
                context = (
                    f"Matched passage:\n{context}\n\nSection context:\n"
                    f"{parent[:remaining]}"
                )
            if heading and heading not in context[:200]:
                context = f"Section: {heading}\n\n{context}"
            if parent and parent != child and row.get("source_cell_range"):
                row["cell_range"] = str(row.get("cell_range") or "") + "; context: " + row["source_cell_range"]
            if row.get("local_section_range"):
                row["cell_range"] = str(row.get("cell_range") or "") + "; section: " + row["local_section_range"]
            row["matched_chunk_text"] = child
            row["chunk_text"] = context
            row["parent_id"] = parent_id
            selected.append(row)
            parent_counts[parent_id] = parent_counts.get(parent_id, 0) + 1
            if len(selected) >= top_k:
                break
        if len(selected) < top_k:
            selected.extend(deferred[: top_k - len(selected)])
        return selected[:top_k]

    def _load_document_meta(self, doc_id: str) -> Dict:
        path = self.documents_dir / f"{doc_id}.json"
        if not path.exists():
            return {}

        try:
            stamp = path.stat()
            fingerprint = (stamp.st_mtime_ns, stamp.st_size)
            cached = self._document_cache.get(doc_id)
            if cached and cached[0] == fingerprint:
                return cached[1]
            with _source_cache_lock:
                data = _read_source_projection(str(path.resolve()), *fingerprint)
            if not isinstance(data, dict):
                return {}
            # Cache source projections only, never ACL/authorization decisions.
            # Updates invalidate by file fingerprint; deletion is checked above.
            if len(self._document_cache) < 32 or doc_id in self._document_cache:
                self._document_cache[doc_id] = (fingerprint, data)
            return data
        except Exception:
            return {}

    def _log(
        self,
        trace_id: str,
        mode: str,
        top_k: int,
        results: int,
        latency_ms: int,
        top_scores: List[float],
        observation: Optional[Dict] = None,
        query: str = "",
    ) -> None:
        observation = observation or default_observation(mode)
        score_text = ",".join(f"{score:.4f}" for score in top_scores)
        self.logger.info(
            "[RETRIEVAL] trace_id=%s mode=%s top_k=%s results=%s latency=%sms "
            "top_scores=%s query_hash=%s rewrite_status=%s rewrite_latency_ms=%s "
            "query_count=%s selected_route=%s retriever_paths=%s "
            "candidate_count_by_path=%s unique_candidate_count=%s "
            "fallback_reason=%s rerank_used=%s protected_original_count=%s "
            "protected_variant_unique_count=%s total_latency_ms=%s",
            trace_id,
            mode,
            top_k,
            results,
            latency_ms,
            score_text,
            hashlib.sha256(query.encode("utf-8")).hexdigest()[:12] if query else "-",
            observation["rewrite_status"],
            observation["rewrite_latency_ms"],
            observation["query_count"],
            observation["selected_route"],
            observation["retriever_paths"],
            observation["candidate_count_by_path"],
            observation["unique_candidate_count"],
            observation["fallback_reason"],
            observation["rerank_used"],
            observation["protected_original_count"],
            observation["protected_variant_unique_count"],
            latency_ms,
        )
