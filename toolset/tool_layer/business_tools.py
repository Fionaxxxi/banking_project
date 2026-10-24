from __future__ import annotations

import ast
import asyncio
import math
import operator
import re
from collections import defaultdict
from typing import Any, Iterable

from .base_tool import BaseTool


def _object_schema(properties: dict[str, Any], required: Iterable[str] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


def _current_identity():
    from agent.authz.context import current_access_context

    return current_access_context.get()


def _require_document_access(doc_id: str) -> None:
    from agent.authz.store import permission_store
    from agent.knowledge.runtime import current_manifest,check

    manifest=current_manifest.get()
    if manifest is not None:
        check()
        if not any(source['document_id']==doc_id for source in manifest['sources']):
            raise PermissionError('document_access_denied')
        return

    context = _current_identity()
    if not permission_store.can_access_document(
        context.user_id,
        context.tenant_id,
        doc_id,
        tenant_admin="admin" in context.roles,
    ):
        raise PermissionError("document_access_denied")


def _load_authorized_document(doc_id):
    from agent.knowledge.runtime import current_manifest,catalog
    if current_manifest.get() is not None:
        _require_document_access(doc_id)
        cat=catalog()
        with cat.transaction() as cur:_,_,version=cat.version(cur,_current_identity(),doc_id)
        if version['collection_name']!='doc_chunks':
            import json
            from agent.knowledge.catalog import digest
            data=cat.objects.get_bytes(version['projection_key'])
            if digest(data)!=version['projection_hash']:raise ValueError('projection_hash_mismatch')
            return json.loads(data)
    from storage.document_store import load_document
    return load_document(doc_id)


class GetDocumentTool(BaseTool):
    @property
    def name(self) -> str:
        return "get_document"

    @property
    def description(self) -> str:
        return "Read an authorized document or a bounded page/section range after retrieval identifies its doc_id."

    @property
    def parameters(self) -> dict[str, Any]:
        return _object_schema(
            {
                "doc_id": {"type": "string", "description": "Authorized document identifier."},
                "section": {"type": "string", "description": "Optional heading or section keyword."},
                "page_start": {"type": "integer", "minimum": 1},
                "page_end": {"type": "integer", "minimum": 1},
                "max_chars": {"type": "integer", "minimum": 200, "maximum": 20000, "default": 8000},
            },
            ("doc_id",),
        )

    def execute(self, **kwargs: Any) -> dict[str, Any]:
        from storage.document_store import load_document

        doc_id = str(kwargs["doc_id"]).strip()
        _require_document_access(doc_id)
        document = _load_authorized_document(doc_id)
        if document is None:
            raise ValueError("document_not_found")
        page_start = kwargs.get("page_start")
        page_end = kwargs.get("page_end")
        if page_start and page_end and page_end < page_start:
            raise ValueError("page_end must be greater than or equal to page_start")
        section = str(kwargs.get("section", "")).strip().casefold()
        selected = []
        for block in document.get("content_blocks") or []:
            page = block.get("page_number")
            if page_start and (page is None or int(page) < int(page_start)):
                continue
            if page_end and (page is None or int(page) > int(page_end)):
                continue
            searchable = " ".join(
                [str(block.get("text", "")), *map(str, block.get("section_path") or [])]
            ).casefold()
            if section and section not in searchable:
                continue
            selected.append(block)
        if selected:
            content = "\n\n".join(_render_block(block) for block in selected)
        else:
            content = str(document.get("content", "")) if not (section or page_start or page_end) else ""
        max_chars = int(kwargs.get("max_chars", 8000))
        return {
            "doc_id": doc_id,
            "title": str(document.get("title", "")),
            "source_url": str(document.get("source_url", "")),
            "section": str(kwargs.get("section", "")),
            "page_range": [page_start, page_end],
            "content": content[:max_chars],
            "truncated": len(content) > max_chars,
            "matched_blocks": len(selected),
        }


class SearchTablesTool(BaseTool):
    def __init__(self, search_tool: BaseTool) -> None:
        self.search_tool = search_tool

    @property
    def name(self) -> str:
        return "search_tables"

    @property
    def description(self) -> str:
        return "Search authorized financial tables while preserving headers, rows, units, pages and source document identifiers."

    @property
    def parameters(self) -> dict[str, Any]:
        return _object_schema(
            {
                "query": {"type": "string"},
                "metrics": {"type": "array", "items": {"type": "string"}},
                "years": {"type": "array", "items": {"type": "integer"}},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
            },
            ("query",),
        )

    def execute(self, **kwargs: Any) -> dict[str, Any]:
        from storage.document_store import load_document

        query = str(kwargs["query"]).strip()
        top_k = int(kwargs.get("top_k", 5))
        metrics = [str(item).strip() for item in kwargs.get("metrics") or [] if str(item).strip()]
        years = [str(item).strip() for item in kwargs.get("years") or [] if str(item).strip()]
        terms = [query, *metrics, *years]
        tokens = {token.casefold() for term in terms for token in re.findall(r"[\w.%]+", term) if len(token) > 1}
        metric_tokens = {
            token.casefold()
            for metric in metrics
            for token in re.findall(r"[\w.%]+", metric)
            if len(token) > 1
        }
        candidates = self.search_tool.search(query=query, top_k=min(20, max(top_k * 2, 5)), mode="hybrid")
        tables: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        seen_documents: set[str] = set()
        from retrieval.financial_metrics import financial_line_coverage, financial_line_hits, table_label_coverage
        metric_query=query + " " + " ".join(metrics)
        for candidate in candidates:
            doc_id = str(candidate.get("doc_id", ""))
            if not doc_id or doc_id in seen_documents:
                continue
            _require_document_access(doc_id)
            seen_documents.add(doc_id)
            document = _load_authorized_document(doc_id) or {}
            page_texts = defaultdict(list)
            structured_hits = defaultdict(set)
            for source_block in document.get("content_blocks") or []:
                if source_block.get("page_number") and str(source_block.get("block_type")) != "table":
                    page_texts[source_block["page_number"]].append(_render_block(source_block))
            for index, block in enumerate(document.get("content_blocks") or []):
                if str(block.get("block_type", "")) != "table":
                    continue
                if document.get('metadata',{}).get('parse_result_v2') and block.get('metadata',{}).get('table_acceptance')!='accepted':
                    continue
                table_id = str(block.get("table_id") or block.get("block_id") or f"{doc_id}:table:{index}")
                key = (doc_id, table_id)
                if key in seen:
                    continue
                text = _render_block(block)
                normalized_text = text.casefold()
                page_context = "\n\n".join(page_texts.get(block.get("page_number"), []))[:3000]
                # Explicit metric constraints are hard constraints. Without
                # this guard, generic query words such as "ratio" or "bank"
                # can turn an unrelated table into apparently valid evidence.
                if metric_tokens and not any(token in normalized_text for token in metric_tokens):
                    continue
                if years and not any(year in normalized_text or year in page_context for year in years):
                    continue
                lexical = sum(1 for token in tokens if token in normalized_text)
                # A capped lexical bonus made all tables matching five generic
                # query terms tie, so first-page biographies beat balance sheets.
                hits=financial_line_hits(metric_query,text)
                structured_hits[block.get("page_number")].update(hits)
                coverage = max(financial_line_coverage(metric_query, text),table_label_coverage(metric_query,block))
                score = min(1.0, float(candidate.get("score", 0.0)) * 0.5
                            + 0.15 * lexical / (lexical + 1) + 0.35 * coverage)
                if tokens and lexical == 0:
                    continue
                seen.add(key)
                tables.append(
                    {
                        "doc_id": doc_id,
                        "title": document.get("title", candidate.get("title", "")),
                        "table_id": table_id,
                        "headers": block.get("headers") or [],
                        "rows": (block.get("rows") or [])[:50],
                        "page_number": block.get("page_number"),
                        "page_context": page_context,
                        "cell_range": block.get("cell_range", ""),
                        "source_regions":block.get('metadata',{}).get('source_regions',[]),
                        "location_status":'available' if block.get('metadata',{}).get('source_regions') else 'native_anchor',
                        "unit": block.get("unit", ""),
                        "source_url": document.get("source_url", candidate.get("source_url", "")),
                        "score": round(score, 6),
                        "_financial_hits": hits,
                    }
                )
            # Native PDF text is authoritative even when table detection misses
            # alternate rows. Return it explicitly as page text, never invent a
            # cell grid or claim this fallback is a detected structured table.
            for page,parts in page_texts.items():
                text="\n\n".join(parts)[:6000]
                hits=financial_line_hits(metric_query,text)
                if not (hits-structured_hits[page]):continue
                if years and not any(year in text for year in years):continue
                tables.append({'doc_id':doc_id,'title':document.get('title',doc_id),
                    'table_id':f'page:{page}:native_text','extraction_kind':'native_page_text',
                    'headers':[],'rows':[],'page_number':page,'page_context':text,
                    'source_url':document.get('source_url',''),'unit':'','cell_range':'',
                    'score':min(1.0,float(candidate.get('score',0))*.5+.15+.35*financial_line_coverage(metric_query,text)),
                    '_financial_hits':hits})
        tables.sort(key=lambda row: row["score"], reverse=True)
        selected=[];covered=set()
        for row in tables:
            if not selected or row['_financial_hits']-covered:
                selected.append(row);covered.update(row['_financial_hits'])
                if len(selected)>=top_k:break
        if len(selected)<top_k:
            selected.extend(row for row in tables if all(row is not x for x in selected))
        selected=selected[:top_k]
        for row in selected:row.pop('_financial_hits',None)
        return {"query": query, "count": len(selected), "tables": selected}


class CalculateTool(BaseTool):
    _BINARY = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Pow: operator.pow,
        ast.Mod: operator.mod,
    }
    _UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
    _FUNCTIONS = {"abs": abs, "round": round, "min": min, "max": max, "sqrt": math.sqrt}

    @property
    def name(self) -> str:
        return "calculate"

    @property
    def description(self) -> str:
        return "Safely calculate financial formulas and unit conversions from explicit numeric variables; never use for retrieving facts."

    @property
    def parameters(self) -> dict[str, Any]:
        return _object_schema(
            {
                "expression": {"type": "string"},
                "variables": {"type": "object"},
                "precision": {"type": "integer", "minimum": 0, "maximum": 10, "default": 4},
                "unit": {"type": "string"},
            },
            ("expression",),
        )

    def execute(self, **kwargs: Any) -> dict[str, Any]:
        expression = str(kwargs["expression"]).strip()
        variables = kwargs.get("variables") or {}
        if not isinstance(variables, dict) or len(variables) > 50:
            raise ValueError("variables must be an object with at most 50 entries")
        normalized = {}
        for name, value in variables.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(name)) or isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("variables must have safe identifiers and numeric values")
            normalized[str(name)] = float(value)
        tree = ast.parse(expression, mode="eval")
        value = self._evaluate(tree.body, normalized)
        if not math.isfinite(float(value)):
            raise ValueError("calculation produced a non-finite value")
        precision = int(kwargs.get("precision", 4))
        return {
            "expression": expression,
            "variables": normalized,
            "value": round(float(value), precision),
            "unit": str(kwargs.get("unit", "")),
            "precision": precision,
        }

    @classmethod
    def _evaluate(cls, node: ast.AST, variables: dict[str, float]) -> float:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name) and node.id in variables:
            return variables[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in cls._BINARY:
            return cls._BINARY[type(node.op)](cls._evaluate(node.left, variables), cls._evaluate(node.right, variables))
        if isinstance(node, ast.UnaryOp) and type(node.op) in cls._UNARY:
            return cls._UNARY[type(node.op)](cls._evaluate(node.operand, variables))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in cls._FUNCTIONS and not node.keywords:
            return cls._FUNCTIONS[node.func.id](*[cls._evaluate(item, variables) for item in node.args])
        raise ValueError("expression contains an unsupported operation")


class CompareEvidenceTool(BaseTool):
    @property
    def name(self) -> str:
        return "compare_evidence"

    @property
    def description(self) -> str:
        return "Build a symmetric comparison matrix from already retrieved structured evidence without inventing missing values."

    @property
    def parameters(self) -> dict[str, Any]:
        return _object_schema(
            {
                "entities": {"type": "array", "items": {"type": "string"}},
                "dimensions": {"type": "array", "items": {"type": "string"}},
                "evidence": {"type": "array", "items": {"type": "object"}},
            },
            ("entities", "dimensions", "evidence"),
        )

    def execute(self, **kwargs: Any) -> dict[str, Any]:
        entities = [str(item).strip() for item in kwargs["entities"] if str(item).strip()]
        dimensions = [str(item).strip() for item in kwargs["dimensions"] if str(item).strip()]
        evidence = kwargs["evidence"]
        if not 2 <= len(entities) <= 10 or not 1 <= len(dimensions) <= 20 or not isinstance(evidence, list):
            raise ValueError("comparison requires 2-10 entities, 1-20 dimensions and evidence")
        values: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
        for item in evidence[:100]:
            if not isinstance(item, dict):
                continue
            entity, dimension = str(item.get("entity", "")).strip(), str(item.get("dimension", "")).strip()
            if entity not in entities or dimension not in dimensions:
                continue
            values[(entity, dimension)].append(
                {
                    "value": str(item.get("value", "")).strip(),
                    "evidence_id": str(item.get("evidence_id", "")).strip(),
                    "source": str(item.get("source", "")).strip(),
                }
            )
        matrix, missing, conflicts = [], [], []
        for dimension in dimensions:
            row: dict[str, Any] = {"dimension": dimension}
            for entity in entities:
                items = values.get((entity, dimension), [])
                unique = {item["value"] for item in items if item["value"]}
                row[entity] = items[0] if items else None
                if not items:
                    missing.append({"entity": entity, "dimension": dimension})
                elif len(unique) > 1:
                    conflicts.append({"entity": entity, "dimension": dimension, "values": sorted(unique)})
            matrix.append(row)
        return {"entities": entities, "dimensions": dimensions, "matrix": matrix, "missing": missing, "conflicts": conflicts}


class RecallMemoryTool(BaseTool):
    @property
    def name(self) -> str:
        return "recall_memory"

    @property
    def description(self) -> str:
        return "Recall the current user's isolated long-term profile and relevant memories for personalization, never as authoritative financial evidence."

    @property
    def parameters(self) -> dict[str, Any]:
        return _object_schema(
            {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
                "categories": {"type": "array", "items": {"type": "string"}},
            },
            ("query",),
        )

    def execute(self, **kwargs: Any) -> dict[str, Any]:
        from agent.memory import LongTermMemoryStore, MemoryNamespace

        context = _current_identity()
        namespace = MemoryNamespace(context.tenant_id, context.user_id)
        from agent.memory.long_term import create_long_term_memory_store
        store = create_long_term_memory_store()
        categories = {str(item) for item in kwargs.get("categories") or []}
        rows = store.recall(namespace, str(kwargs["query"]), top_k=int(kwargs.get("top_k", 5)))
        if categories:
            rows = [row for row in rows if row.get("category") in categories]
        return {
            "namespace": {"tenant_id": context.tenant_id, "user_id": context.user_id},
            "profile": store.get_profile(namespace),
            "memories": [
                {key: row.get(key) for key in ("id", "content", "category", "tier", "importance", "confidence", "score")}
                for row in rows
            ],
            "usage": "personalization_only",
        }


class WebResearchTool(BaseTool):
    @property
    def name(self) -> str:
        return "web_research"

    @property
    def description(self) -> str:
        return "Search configured public web sources for Deep Research with domain filtering, source quality labels and bounded results."

    @property
    def parameters(self) -> dict[str, Any]:
        return _object_schema(
            {
                "query": {"type": "string"},
                "allowed_domains": {"type": "array", "items": {"type": "string"}},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
            },
            ("query",),
        )

    def execute(self, **kwargs: Any) -> dict[str, Any]:
        from urllib.parse import urlsplit
        from agent.webresearch.client import WebResearchClient

        client = WebResearchClient()
        if not client.search_endpoint:
            return {"status": "not_configured", "query": kwargs["query"], "results": []}
        rows = asyncio.run(client.search(str(kwargs["query"]), limit=int(kwargs.get("max_results", 5))))
        domains = {str(item).casefold().lstrip(".") for item in kwargs.get("allowed_domains") or []}
        results = []
        for row in rows:
            host = (urlsplit(row.url).hostname or "").casefold()
            if domains and not any(host == domain or host.endswith("." + domain) for domain in domains):
                continue
            results.append({"title": row.title, "url": row.url, "snippet": row.snippet, "quality": row.quality})
        return {"status": "success", "query": kwargs["query"], "count": len(results), "results": results}


class GenerateReportTool(BaseTool):
    @property
    def name(self) -> str:
        return "generate_report"

    @property
    def description(self) -> str:
        return "Generate a traceable Markdown report draft from approved evidence; formal export remains behind the Research approval workflow."

    @property
    def parameters(self) -> dict[str, Any]:
        return _object_schema(
            {
                "title": {"type": "string"},
                "sections": {"type": "array", "items": {"type": "string"}},
                "evidence": {"type": "array", "items": {"type": "object"}},
                "format": {"type": "string", "enum": ["markdown", "md"]},
            },
            ("title", "sections", "evidence"),
        )

    def execute(self, **kwargs: Any) -> dict[str, Any]:
        title = str(kwargs["title"]).strip()
        sections = [str(item).strip() for item in kwargs["sections"] if str(item).strip()]
        evidence = kwargs["evidence"]
        if not title or not sections or not isinstance(evidence, list):
            raise ValueError("title, sections and evidence are required")
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in evidence[:200]:
            if isinstance(item, dict):
                grouped[str(item.get("section", sections[0]))].append(item)
        lines = [f"# {title}", "", "> 状态：草稿；正式导出前需要完成研究报告审批。", ""]
        used_ids = []
        missing = []
        for section in sections:
            lines.extend([f"## {section}", ""])
            items = grouped.get(section, [])
            if not items:
                lines.extend(["_该章节暂无已批准证据。_", ""])
                missing.append(section)
                continue
            for item in items:
                evidence_id = str(item.get("evidence_id", "")).strip()
                content = str(item.get("content") or item.get("excerpt") or "").strip()
                if not evidence_id or not content:
                    continue
                used_ids.append(evidence_id)
                lines.append(f"- {content} `[{evidence_id}]`")
            lines.append("")
        return {
            "status": "draft",
            "format": "markdown",
            "content": "\n".join(lines).strip() + "\n",
            "evidence_ids": list(dict.fromkeys(used_ids)),
            "missing_sections": missing,
            "requires_final_approval": True,
        }


def _render_block(block: dict[str, Any]) -> str:
    if str(block.get("block_type", "")) == "table":
        headers = [str(item) for item in block.get("headers") or []]
        rows = [[str(cell) for cell in row] for row in block.get("rows") or []]
        width = max([len(headers), *(len(row) for row in rows)] or [0])
        if not width:
            return ""
        headers += [""] * (width - len(headers))
        lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * width) + " |"]
        lines.extend("| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows)
        return "\n".join(lines)
    return str(block.get("text", "")).strip()


def build_business_tools(search_tool: BaseTool) -> list[BaseTool]:
    return [
        GetDocumentTool(),
        SearchTablesTool(search_tool),
        CalculateTool(),
        CompareEvidenceTool(),
        RecallMemoryTool(),
        WebResearchTool(),
        GenerateReportTool(),
    ]
