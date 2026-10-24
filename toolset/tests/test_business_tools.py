import asyncio
import json
from pathlib import Path

import pytest

from agent.authz.context import current_access_context
from agent.authz.models import AccessContext
from agent.authz.store import PermissionStore
from agent.memory.long_term import LongTermMemoryStore, MemoryNamespace
from tool_layer.business_tools import (
    CalculateTool,
    CompareEvidenceTool,
    GenerateReportTool,
    GetDocumentTool,
    RecallMemoryTool,
    SearchTablesTool,
    WebResearchTool,
)


class FakeSearch:
    def search(self, **_kwargs):
        return [{"doc_id": "doc-1", "title": "Liquidity", "score": .8, "source_url": "doc://1"}]


def test_financial_table_rows_rank_above_generic_year_and_company_matches(monkeypatch, tmp_path):
    authz=PermissionStore(str(tmp_path/'financial-table-acl.db'))
    authz.upsert_user('u','User',tenant_id='t1')
    authz.set_document_acl('doc-1','t1','Issuer','all',[])
    monkeypatch.setattr('agent.authz.store.permission_store',authz)
    document={'title':'Issuer annual report','content_blocks':[
        {'block_type':'text','page_number':7,'text':'Consolidated balance sheets, December 31 2024 and 2023; USD million'},
        {'block_type':'table','table_id':'officers','page_number':1,'headers':['Issuer 2024 total current assets query terms'], 'rows':[['Current officer','2024']]},
        {'block_type':'table','table_id':'balance','page_number':7,'headers':['Assets'], 'rows':[['Total current assets','1250'],['Total current liabilities','2811']]},
    ]}
    monkeypatch.setattr('storage.document_store.load_document',lambda _:document)
    token=current_access_context.set(AccessContext(user_id='u',tenant_id='t1'))
    try:
        result=SearchTablesTool(FakeSearch()).execute(query='Issuer 2024 total current assets and current liabilities',years=[2024],top_k=1)
    finally:current_access_context.reset(token)
    assert result['tables'][0]['table_id']=='balance'
    assert 'USD million' in result['tables'][0]['page_context']


def test_missing_detected_row_uses_explicit_native_page_and_covers_both_operands(monkeypatch,tmp_path):
    authz=PermissionStore(str(tmp_path/'native-table-acl.db'));authz.set_document_acl('doc-1','t1','Issuer','all',[])
    authz.upsert_user('u','User',tenant_id='t1')
    monkeypatch.setattr('agent.authz.store.permission_store',authz)
    document={'title':'Issuer annual report','content_blocks':[
        {'block_type':'text','page_number':7,'text':'Balance sheets 2024 2023 USD million\nProperty and equipment, net\n253\n282'},
        {'block_type':'table','table_id':'shares','page_number':7,'headers':[],'rows':[['Common stock 2024 2023','100']]},
        {'block_type':'text','page_number':8,'text':'Income statement 2024 2023 USD million'},
        {'block_type':'table','table_id':'revenue','page_number':8,'headers':['Revenue','2024','2023'],'rows':[['Total revenue','6489','7000']]},
    ]}
    monkeypatch.setattr('storage.document_store.load_document',lambda _:document)
    token=current_access_context.set(AccessContext(user_id='u',tenant_id='t1'))
    try:result=SearchTablesTool(FakeSearch()).execute(query='Revenue divided by average net PP&E',years=[2024,2023],top_k=2)
    finally:current_access_context.reset(token)
    assert {row['page_number'] for row in result['tables']}=={7,8}
    native=next(row for row in result['tables'] if row.get('extraction_kind')=='native_page_text')
    assert native['rows']==[] and native['headers']==[] and 'Property and equipment' in native['page_context']


def test_calculate_uses_safe_ast_and_rejects_code_execution():
    tool = CalculateTool()
    result = tool.execute(expression="assets / outflow * 100", variables={"assets": 157, "outflow": 100}, precision=2, unit="%")
    assert result["value"] == 157.0
    with pytest.raises(ValueError, match="unsupported"):
        tool.execute(expression="__import__('os').system('whoami')")


def test_compare_evidence_preserves_missing_and_conflicts():
    result = CompareEvidenceTool().execute(
        entities=["BIS", "ECB"],
        dimensions=["LCR", "NSFR"],
        evidence=[
            {"entity": "ECB", "dimension": "LCR", "value": "157%", "evidence_id": "e1"},
            {"entity": "ECB", "dimension": "LCR", "value": "158%", "evidence_id": "e2"},
        ],
    )
    assert result["matrix"][0]["ECB"]["value"] == "157%"
    assert result["conflicts"]
    assert {row["entity"] for row in result["missing"]} >= {"BIS"}


def test_generate_report_is_draft_and_never_hides_missing_sections():
    result = GenerateReportTool().execute(
        title="流动性报告",
        sections=["结论", "风险"],
        evidence=[{"section": "结论", "evidence_id": "ev-1", "content": "LCR为157%。"}],
        format="markdown",
    )
    assert result["status"] == "draft"
    assert result["requires_final_approval"] is True
    assert result["missing_sections"] == ["风险"]
    assert "[ev-1]" in result["content"]


def test_web_research_reports_not_configured(monkeypatch):
    monkeypatch.delenv("WEB_SEARCH_ENDPOINT", raising=False)
    result = WebResearchTool().execute(query="Basel III", max_results=3)
    assert result == {"status": "not_configured", "query": "Basel III", "results": []}


def test_document_and_table_tools_enforce_acl(monkeypatch, tmp_path):
    authz = PermissionStore(str(tmp_path / "authz.sqlite3"))
    authz.upsert_user("u1", "User", tenant_id="t1")
    authz.set_document_acl("doc-1", "t1", "Liquidity", "users", ["u1"])
    monkeypatch.setattr("agent.authz.store.permission_store", authz)
    document = {
        "doc_id": "doc-1", "title": "Liquidity", "source_url": "doc://1", "content": "full",
        "content_blocks": [{"block_type": "table", "table_id": "t-1", "headers": ["Metric", "2025"], "rows": [["LCR", "157%"]], "page_number": 7}],
    }
    monkeypatch.setattr("storage.document_store.load_document", lambda doc_id: document if doc_id == "doc-1" else None)
    token = current_access_context.set(AccessContext(user_id="u1", tenant_id="t1", roles=set()))
    try:
        loaded = GetDocumentTool().execute(doc_id="doc-1")
        tables = SearchTablesTool(FakeSearch()).execute(query="LCR 2025", top_k=5)
    finally:
        current_access_context.reset(token)
    assert loaded["matched_blocks"] == 1
    assert tables["tables"][0]["rows"] == [["LCR", "157%"]]


def test_table_tool_rejects_unrelated_tables_when_metrics_are_explicit(monkeypatch, tmp_path):
    authz = PermissionStore(str(tmp_path / "authz.sqlite3"))
    authz.upsert_user('u1','User',tenant_id='t1')
    authz.set_document_acl("doc-1", "t1", "Capital", "all", [])
    monkeypatch.setattr("agent.authz.store.permission_store", authz)
    document = {
        "doc_id": "doc-1",
        "title": "Capital",
        "content_blocks": [
            {
                "block_type": "table",
                "table_id": "capital-table",
                "headers": ["Metric", "2025"],
                "rows": [["CET1", "14%"]],
            }
        ],
    }
    monkeypatch.setattr("storage.document_store.load_document", lambda _doc_id: document)
    token = current_access_context.set(AccessContext(user_id="u1", tenant_id="t1"))
    try:
        result = SearchTablesTool(FakeSearch()).execute(
            query="bank ratio 2025",
            metrics=["LCR", "NSFR"],
            top_k=5,
        )
    finally:
        current_access_context.reset(token)

    assert result == {"query": "bank ratio 2025", "count": 0, "tables": []}


def test_document_tool_denies_other_user(monkeypatch, tmp_path):
    authz = PermissionStore(str(tmp_path / "authz.sqlite3"))
    authz.upsert_user("u1", "User", tenant_id="t1")
    authz.set_document_acl("doc-1", "t1", "Liquidity", "users", ["u1"])
    monkeypatch.setattr("agent.authz.store.permission_store", authz)
    token = current_access_context.set(AccessContext(user_id="u2", tenant_id="t1"))
    try:
        with pytest.raises(PermissionError, match="document_access_denied"):
            GetDocumentTool().execute(doc_id="doc-1")
    finally:
        current_access_context.reset(token)


def test_recall_memory_is_user_namespaced(monkeypatch, tmp_path):
    store = LongTermMemoryStore(tmp_path / "memory.sqlite3")
    store.remember(MemoryNamespace("t1", "u1"), "关注LCR", category="metric")
    monkeypatch.setattr('agent.memory.long_term.create_long_term_memory_store',lambda:store)
    monkeypatch.setattr("agent.memory.long_term.LongTermMemoryStore.__init__", lambda self, db_path=None: setattr(self, "db_path", store.db_path) or setattr(self, "_lock", store._lock))
    token = current_access_context.set(AccessContext(user_id="u1", tenant_id="t1"))
    try:
        result = RecallMemoryTool().execute(query="LCR", top_k=3)
    finally:
        current_access_context.reset(token)
    assert result["namespace"] == {"tenant_id": "t1", "user_id": "u1"}
    assert result["memories"][0]["content"] == "关注LCR"
