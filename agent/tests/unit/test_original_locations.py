from agent.agent import Agent
from agent.formatter.answer_formatter import AnswerFormatter


def test_original_page_survives_to_chat_citation():
    evidence = [{"doc_id": "d", "chunk_id": "c", "title": "Financial report", "content": "Cash 123", "score": .9, "page_start": 60, "page_end": 60}]
    rows = Agent._to_retrieval_results(evidence)
    response = AnswerFormatter().format_success("trace", "Cash is 123 [1]", rows)
    assert response.citations[0].page_start == 60
    assert response.citations[0].page_end == 60


def test_missing_location_is_not_fabricated():
    evidence = [{"doc_id": "d", "chunk_id": "c", "title": "Legacy", "content": "Cash 123", "score": .9}]
    rows = Agent._to_retrieval_results(evidence)
    response = AnswerFormatter().format_success("trace", "Cash is 123 [1]", rows)
    assert response.citations[0].page_start is None
    assert response.citations[0].cell_range == ""


def test_table_evidence_keeps_original_page_headers_and_location():
    from agent.tools.executor import ToolExecutor
    rows=ToolExecutor._evidence_from_tool_data('search_tables', {'tables':[{
        'doc_id':'d','table_id':'page:7:table:0','page_number':7,
        'page_context':'Consolidated balance sheets\n2024 2023\nUSD million',
        'headers':['Assets'],'rows':[['Total current assets','125']], 'score':.9,
    }]}, {'query':'current assets'},1)
    assert rows[0].page_start==rows[0].page_end==7
    assert rows[0].table_id=='page:7:table:0'
    assert '2024 2023' in rows[0].content and 'USD million' in rows[0].content


def test_native_page_fallback_does_not_claim_detected_table_cells():
    from agent.tools.executor import ToolExecutor
    row=ToolExecutor._evidence_from_tool_data('search_tables',{'tables':[{
        'doc_id':'d','table_id':'page:7:native_text','page_number':7,
        'extraction_kind':'native_page_text','page_context':'Property and equipment, net 253 282','score':.9,
    }]},{'query':'PP&E'},1)[0]
    assert row.chunk_id=='d:page:7:native_text'
    assert row.retrieval_mode=='document_read' and row.table_id=='' and row.cell_range==''
    assert row.page_start==row.page_end==7 and 'Matched table' not in row.content
