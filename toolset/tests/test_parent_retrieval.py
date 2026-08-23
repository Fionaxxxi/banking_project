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
