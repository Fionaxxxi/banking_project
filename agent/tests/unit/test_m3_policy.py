import pytest
from agent.policy import IntentPolicyRouter
from agent.schemas.query_plan import QueryPlan,QueryIntent
pytestmark=pytest.mark.no_storage

def route(query):
    return IntentPolicyRouter().route(QueryPlan(original_query=query,standalone_query=query,intent=QueryIntent.KNOWLEDGE_QA))

def test_ordinary_text_never_enables_vision(monkeypatch):
    monkeypatch.setenv('KNOWLEDGE_MULTIMODAL_ENABLED','true')
    assert 'inspect_document_region' not in route('What was HSBC net income in 2025?').candidate_tools
    assert 'query_table_cells' not in route('What was HSBC net income in 2025?').candidate_tools

def test_explicit_multimodal_tools_only(monkeypatch):
    monkeypatch.setenv('KNOWLEDGE_MULTIMODAL_ENABLED','true')
    assert 'inspect_document_region' in route('Analyze this chart region.').candidate_tools
    assert 'calculate_from_evidence' in route('Use accepted cells to calculate revenue growth.').candidate_tools
    monkeypatch.setenv('KNOWLEDGE_MULTIMODAL_ENABLED','false')
    assert 'inspect_document_region' not in route('Analyze this chart region.').candidate_tools
