import json
import hashlib
import logging
import time
from contextvars import copy_context
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any, Callable

from pydantic import ValidationError

from agent.config.settings import settings
from agent.schemas.tool_execution import Evidence, ToolExecutionResult
from agent.tools.registry import ToolRegistryAdapter
from toolset.tool_layer import BaseTool
from agent.authz import AccessContext, PolicyEngine, ResourcePolicy, AuditEvent, AuditSink


class ToolExecutor:
    """Validate and execute Toolset-owned tools with request-local results."""

    def __init__(
        self,
        registry: ToolRegistryAdapter,
        *,
        timeout_ms: int | None = None,
        logger: logging.Logger | None = None,
        access_context: AccessContext | None = None,
        policy_engine: PolicyEngine | None = None,
        audit_sink: AuditSink | None = None,
    ) -> None:
        self.registry = registry
        self.timeout_ms = (
            settings.TOOL_TIMEOUT_MS if timeout_ms is None else timeout_ms
        )
        if self.timeout_ms <= 0:
            raise ValueError("timeout_ms must be positive")
        self.logger = logger or logging.getLogger("agent-layer.tools")
        self.access_context = access_context
        self.policy_engine = policy_engine or PolicyEngine()
        self.audit_sink = audit_sink

    def execute(
        self,
        *,
        tool_call_id: str,
        tool_name: str,
        arguments: dict[str, Any] | str,
        trace_id: str,
        retrieval_attempt: int = 1,
        access_context: AccessContext | None = None,
    ) -> ToolExecutionResult:
        """Return a structured result for every execution outcome."""
        started = time.perf_counter()

        tool = self.registry.get(tool_name)
        if tool is None:
            return self._failure(
                tool_call_id,
                tool_name,
                "tool_not_found",
                f"Tool '{tool_name}' is not registered.",
                started,
            )

        context = access_context or self.access_context
        if context is not None:
            resource_id = f"tool:{tool_name}"
            decision = self.policy_engine.decide(
                context, "execute", ResourcePolicy(resource_id=resource_id, required_permissions={f"tool:{tool_name}"})
            )
            if self.audit_sink:
                self.audit_sink.record(AuditEvent(
                    event_type="tool_access", user_id=context.user_id, tenant_id=context.tenant_id,
                    action="execute", resource_id=resource_id,
                    outcome="allowed" if decision.allowed else "denied",
                    trace_id=trace_id, policy_version=context.policy_version,
                ))
            if not decision.allowed:
                return self._failure(tool_call_id, tool_name, "permission_denied", decision.reason, started)

        try:
            parsed_arguments = self._parse_arguments(arguments)
            self._validate_arguments(tool.parameters, parsed_arguments)
        except ValueError as exc:
            return self._failure(
                tool_call_id,
                tool_name,
                "invalid_arguments",
                str(exc),
                started,
            )

        from agent.research.resources import tool_reservation
        tool_reservation(tool.name, parsed_arguments)
        try:
            if tool.name == "search_documents" and callable(
                getattr(tool, "search", None)
            ):
                operation = lambda: self._execute_search(
                    tool,
                    parsed_arguments,
                    trace_id,
                    retrieval_attempt,
                )
            else:
                operation = lambda: self._execute_generic(tool, parsed_arguments)

            data, evidence = self._run_with_timeout(operation)
            if not evidence and isinstance(data, dict):
                evidence = self._evidence_from_tool_data(
                    tool_name,
                    data,
                    parsed_arguments,
                    retrieval_attempt,
                )
        except FutureTimeout:
            return self._failure(
                tool_call_id,
                tool_name,
                "tool_timeout",
                f"Tool execution exceeded {self.timeout_ms} ms.",
                started,
            )
        except (ValidationError, TypeError, ValueError, KeyError) as exc:
            return self._failure(
                tool_call_id,
                tool_name,
                "invalid_tool_result",
                str(exc),
                started,
            )
        except Exception as exc:
            self.logger.exception(
                "[TOOL_EXECUTION] trace_id=%s tool_call_id=%s tool=%s error=%s",
                trace_id,
                tool_call_id,
                tool_name,
                exc.__class__.__name__,
            )
            return self._failure(
                tool_call_id,
                tool_name,
                (
                    "retrieval_error"
                    if tool_name == "search_documents"
                    else "tool_execution_failed"
                ),
                str(exc) or exc.__class__.__name__,
                started,
            )

        try:
            from agent.knowledge.runtime import current_manifest
            from agent.knowledge.evidence import bind_evidence
            evidence=bind_evidence(evidence,current_manifest.get())
        except Exception:
            return self._failure(tool_call_id,tool_name,'unverified_evidence','Tool evidence is outside the authorized source manifest',started)
        result = ToolExecutionResult(
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            success=True,
            data=data,
            evidence=evidence,
            structured_evidence=self._structured_evidence(tool_name,data),
            elapsed_ms=self._elapsed_ms(started),
        )
        self.logger.info(
            "[TOOL_EXECUTION] trace_id=%s tool_call_id=%s tool=%s "
            "success=true evidence=%s elapsed_ms=%s",
            trace_id,
            tool_call_id,
            tool_name,
            len(evidence),
            result.elapsed_ms,
        )
        return result

    @staticmethod
    def _structured_evidence(name,data):
        if name=='query_table_cells':
            return [{key:cell[key] for key in ('evidence_kind','evidence_id','source','source_regions','raw_text','normalized_value','citation_authority')} for cell in data.get('candidates',[])]
        if name=='calculate_from_evidence':
            return [{key:data[key] for key in ('evidence_kind','evidence_id','sources','formula','result','citation_authority','dependencies_complete')}]
        return []

    def _run_with_timeout(
        self,
        operation: Callable[[], tuple[dict[str, Any] | None, list[Evidence]]],
    ) -> tuple[dict[str, Any] | None, list[Evidence]]:
        request_context = copy_context()
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-tool")
        future = pool.submit(request_context.run, operation)
        try:
            return future.result(timeout=self.timeout_ms / 1000)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _execute_generic(
        tool: BaseTool,
        arguments: dict[str, Any],
    ) -> tuple[dict[str, Any], list[Evidence]]:
        from agent.knowledge.runtime import scoped_tool
        raw_result=scoped_tool(tool,arguments)
        if raw_result is None:raw_result = tool.execute(**arguments)
        if isinstance(raw_result, dict):
            data = raw_result
        else:
            data = {"result": raw_result}
        return data, []

    @staticmethod
    def _execute_search(
        tool: BaseTool,
        arguments: dict[str, Any],
        trace_id: str,
        retrieval_attempt: int,
    ) -> tuple[dict[str, Any], list[Evidence]]:
        query = arguments["query"]
        mode = arguments.get("mode", "hybrid")
        top_k = arguments.get("top_k", 5)
        filters = arguments.get("filters")
        min_score = float(getattr(tool, "min_score", 0.0))

        rows = tool.search(
            query=query,
            top_k=top_k,
            mode=mode,
            filters=filters,
            min_score=min_score,
            trace_id=trace_id,
        )
        evidence = [
            Evidence(
                doc_id=row["doc_id"],
                chunk_id=row["chunk_id"],
                chunk_index=row.get("chunk_index", 0),
                title=row["title"],
                content=row.get("chunk_text", row.get("content", "")),
                source_url=row.get("source_url", ""),
                score=row["score"],
                page_start=row.get("page_start"),
                page_end=row.get("page_end"),
                cell_range=row.get("cell_range", ""),
                table_id=row.get("table_id", ""),
                source_regions=row.get('source_regions',[]),location_status=row.get('location_status','unavailable'),
                source=row.get('source'),
                retrieval_query=query,
                retrieval_mode=mode,
                retrieval_attempt=retrieval_attempt,
            )
            for row in rows
        ]
        return {"result_count": len(evidence)}, evidence

    @staticmethod
    def _evidence_from_tool_data(
        tool_name: str,
        data: dict[str, Any],
        arguments: dict[str, Any],
        retrieval_attempt: int,
    ) -> list[Evidence]:
        """Normalize evidence-producing business tools into the Agent contract."""
        query = str(arguments.get("query") or arguments.get("section") or tool_name)
        if tool_name=='wiki_search_evidence':
            return [Evidence(doc_id=r['doc_id'],chunk_id=r['chunk_id'],title=r['title'],content=r.get('chunk_text',r.get('content','')),
                source=r.get('source'),source_url=r.get('source_url',''),score=max(0,min(1,r['score'])),
                source_regions=r.get('source_regions',[]),location_status=r.get('location_status','unavailable'),
                retrieval_query=query,retrieval_mode='hybrid',retrieval_attempt=retrieval_attempt) for r in data.get('original_results',[])]
        if tool_name.startswith('wiki_'):return []
        if tool_name == "get_document":
            content = str(data.get("content", "")).strip()
            if not content:
                return []
            doc_id = str(data.get("doc_id", "")).strip()
            page_range = data.get("page_range") or []
            suffix = "-".join(str(item) for item in page_range if item) or "document"
            return [Evidence(
                doc_id=doc_id,
                chunk_id=f"{doc_id}:{suffix}",
                title=str(data.get("title") or doc_id),
                content=content,
                source_url=str(data.get("source_url", "")),
                score=1.0,
                retrieval_query=query,
                retrieval_mode="document_read",
                retrieval_attempt=retrieval_attempt,
                page_start=page_range[0] if page_range else None,
                page_end=page_range[1] if len(page_range)>1 else None,
                source=data.get('source'),
                source_regions=data.get('source_regions',[]),
            )]
        if tool_name == "search_tables":
            rows = []
            for index, table in enumerate(data.get("tables") or []):
                doc_id = str(table.get("doc_id", "")).strip()
                table_id = str(table.get("table_id") or index)
                if not doc_id:
                    continue
                headers = table.get("headers") or []
                body = table.get("rows") or []
                content = json.dumps({"headers": headers, "rows": body, "unit": table.get("unit", "")}, ensure_ascii=False)
                if table.get("page_context"):
                    content = ("Original page text:\n" + str(table["page_context"]) if table.get("extraction_kind")=="native_page_text"
                               else "Original page context:\n" + str(table["page_context"]) + "\n\nMatched table:\n" + content)
                rows.append(Evidence(
                    doc_id=doc_id,
                    chunk_id=(f"{doc_id}:{table_id}" if table.get("extraction_kind")=="native_page_text" else f"{doc_id}:table:{table_id}"),
                    title=str(table.get("title") or doc_id),
                    content=content,
                    source_url=str(table.get("source_url", "")),
                    score=max(0.0, min(1.0, float(table.get("score", 0.0)))),
                    retrieval_query=query,
                    retrieval_mode="document_read" if table.get("extraction_kind")=="native_page_text" else "table",
                    retrieval_attempt=retrieval_attempt,
                    page_start=table.get("page_number"),
                    page_end=table.get("page_number"),
                    table_id="" if table.get("extraction_kind")=="native_page_text" else table_id,
                    cell_range=table.get("cell_range", ""),
                    source_regions=table.get('source_regions',[]),location_status=table.get('location_status','unavailable'),
                    source=table.get('source'),
                ))
            return rows
        if tool_name == "web_research":
            rows = []
            for index, item in enumerate(data.get("results") or []):
                url = str(item.get("url", "")).strip()
                snippet = str(item.get("snippet", "")).strip()
                if not url or not snippet:
                    continue
                rows.append(Evidence(
                    doc_id=f"web:{hashlib.sha256(url.encode()).hexdigest()[:16]}",
                    chunk_id=f"web:{hashlib.sha256((url + snippet).encode()).hexdigest()[:20]}",
                    title=str(item.get("title") or url),
                    content=snippet,
                    source_url=url,
                    score=0.7 if item.get("quality") in {"official", "high"} else 0.5,
                    retrieval_query=query,
                    retrieval_mode="web",
                    retrieval_attempt=retrieval_attempt,
                ))
            return rows
        return []

    @staticmethod
    def _parse_arguments(arguments: dict[str, Any] | str) -> dict[str, Any]:
        if isinstance(arguments, dict):
            return dict(arguments)
        if not isinstance(arguments, str):
            raise ValueError("arguments must be a JSON object or dictionary")
        try:
            parsed = json.loads(arguments)
        except json.JSONDecodeError as exc:
            raise ValueError("arguments are not valid JSON") from exc
        if not isinstance(parsed, dict):
            raise ValueError("arguments JSON must contain an object")
        return parsed

    @classmethod
    def _validate_arguments(
        cls,
        schema: dict[str, Any],
        arguments: dict[str, Any],
    ) -> None:
        if schema.get("type", "object") != "object":
            raise ValueError("tool parameter schema must describe an object")

        properties = schema.get("properties", {})
        required = schema.get("required", [])
        missing = [name for name in required if name not in arguments]
        if missing:
            raise ValueError(
                f"missing required argument(s): {', '.join(sorted(missing))}"
            )

        if schema.get("additionalProperties") is False:
            unknown = sorted(set(arguments) - set(properties))
            if unknown:
                raise ValueError(f"unknown argument(s): {', '.join(unknown)}")

        for name, value in arguments.items():
            field_schema = properties.get(name)
            if not field_schema:
                continue
            cls._validate_value(name, value, field_schema)

    @staticmethod
    def _validate_value(
        name: str,
        value: Any,
        schema: dict[str, Any],
    ) -> None:
        expected = schema.get("type")
        type_map = {
            "string": str,
            "integer": int,
            "number": (int, float),
            "boolean": bool,
            "object": dict,
            "array": list,
        }
        python_type = type_map.get(expected)
        if python_type is not None:
            type_matches = isinstance(value, python_type)
            if expected in {"integer", "number"} and isinstance(value, bool):
                type_matches = False
            if not type_matches:
                raise ValueError(f"argument '{name}' must be {expected}")

        if "enum" in schema and value not in schema["enum"]:
            raise ValueError(f"argument '{name}' is not an allowed value")
        if "minimum" in schema and value < schema["minimum"]:
            raise ValueError(f"argument '{name}' is below the minimum")
        if "maximum" in schema and value > schema["maximum"]:
            raise ValueError(f"argument '{name}' exceeds the maximum")

    def _failure(
        self,
        tool_call_id: str,
        tool_name: str,
        error_code: str,
        error_message: str,
        started: float,
    ) -> ToolExecutionResult:
        result = ToolExecutionResult(
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            success=False,
            error_code=error_code,
            error_message=error_message,
            elapsed_ms=self._elapsed_ms(started),
        )
        self.logger.warning(
            "[TOOL_EXECUTION] tool_call_id=%s tool=%s success=false "
            "error_code=%s elapsed_ms=%s",
            tool_call_id,
            tool_name,
            error_code,
            result.elapsed_ms,
        )
        return result

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return max(0, int((time.perf_counter() - started) * 1000))
