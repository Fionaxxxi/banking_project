from pathlib import Path
import json

from tool_layer.search_tool import SearchTool


def test_parent_diversity_and_context_expansion(tmp_path: Path):
    tool = SearchTool(documents_dir=str(tmp_path), backend=object())
    rows = [
        {"doc_id": "d", "chunk_id": "c1", "chunk_index": 0, "chunk_text": "child 1", "parent_text": "full parent A", "parent_id": "p1", "heading": "A", "score": .9},
        {"doc_id": "d", "chunk_id": "c2", "chunk_index": 1, "chunk_text": "child 2", "parent_text": "full parent A", "parent_id": "p1", "heading": "A", "score": .8},
        {"doc_id": "d", "chunk_id": "c3", "chunk_index": 2, "chunk_text": "child 3", "parent_text": "full parent A", "parent_id": "p1", "heading": "A", "score": .7},
        {"doc_id": "d2", "chunk_id": "c4", "chunk_index": 0, "chunk_text": "child B", "parent_text": "full parent B", "parent_id": "p2", "heading": "B", "score": .6},
    ]
    result = tool._parent_diversify_and_expand(rows, 3)
    assert [row["chunk_id"] for row in result] == ["c1", "c2", "c4"]
    assert result[0]["matched_chunk_text"] == "child 1"
    assert "full parent A" in result[0]["chunk_text"]


def test_reported_query_cannot_cite_same_value_from_constant_currency_section(tmp_path):
    tool=SearchTool(documents_dir=str(tmp_path),backend=object())
    rows=[
        {"doc_id":"workbook","chunk_id":"constant","chunk_text":"Profit before tax 32309 29903","local_section":"Constant currency ($m)","local_section_range":"'Income'!A46","parent_id":"constant"},
        {"doc_id":"workbook","chunk_id":"reported","chunk_text":"Profit before tax 32309 30348","local_section":"Consolidated income statement","local_section_range":"'Income'!A2","parent_id":"reported"},
    ]
    found=tool._parent_diversify_and_expand(rows,1,query="What is reported profit before tax, not constant currency?")
    assert [r['chunk_id'] for r in found]==['reported']
    assert tool._parent_diversify_and_expand(rows[:1],1,query="What is reported profit before tax?")==[]
    constant=tool._parent_diversify_and_expand(rows,1,query="What is constant currency profit, rather than reported?")
    assert constant[0]['chunk_id']=='constant'
