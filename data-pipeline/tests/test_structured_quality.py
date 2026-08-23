from models.document import BlockType, ContentBlock, CellIR, Document
from pipeline.structured_quality import assess_document, assess_table


def test_table_quality_reports_ragged_rows_and_missing_provenance():
    block = ContentBlock(
        block_type=BlockType.TABLE,
        headers=["项目", "金额"],
        rows=[["收入", "100"], ["成本"]],
        cells=[CellIR(cell_id="1", row_index=1, column_index=0, raw_value="收入")],
    )
    result = assess_table(block)
    assert result["quality_score"] < 1
    assert "ragged_rows:1" in result["warnings"]
    assert "missing_cell_provenance:1" in result["warnings"]


def test_document_quality_aggregates_tables():
    document = Document(doc_id="d", title="t", content="", space="s", address="a", last_updated="now", content_blocks=[])
    assert assess_document(document) == {"table_count": 0, "quality_score": 1.0, "tables": []}
