from models.document import BlockType, ContentBlock
from pipeline.chunker import chunk_from_blocks


def _embed(texts):
    mapping = {
        "风险评级适用于企业客户。": [1.0, 0.0],
        "评级结果每季度复核。": [0.9, 0.1],
        "抵押物由评估机构估值。": [0.0, 1.0],
    }
    return [mapping.get(text.lstrip("# "), [0.5, 0.5]) for text in texts]


def test_semantic_sections_create_parent_children_and_neighbors():
    blocks = [
        ContentBlock(block_type=BlockType.HEADING, level=1, text="风险管理"),
        ContentBlock(block_type=BlockType.PARAGRAPH, text="风险评级适用于企业客户。"),
        ContentBlock(block_type=BlockType.PARAGRAPH, text="评级结果每季度复核。"),
        ContentBlock(block_type=BlockType.PARAGRAPH, text="抵押物由评估机构估值。"),
    ]
    chunks = chunk_from_blocks(blocks, "doc", chunk_size=35, overlap=0, semantic_threshold=.5, semantic_embedder=_embed)
    assert len(chunks) >= 2
    assert len({chunk.parent_id for chunk in chunks}) == 1
    assert all(chunk.heading == "风险管理" for chunk in chunks)
    assert chunks[0].next_chunk_id == chunks[1].chunk_id
    assert chunks[1].previous_chunk_id == chunks[0].chunk_id


def test_large_table_is_split_by_rows_with_headers_repeated():
    table = ContentBlock(
        block_type=BlockType.TABLE, table_id="t1", headers=["机构", "指标"],
        rows=[[f"分行{i}", str(i)] for i in range(12)],
    )
    chunks = chunk_from_blocks([table], "doc", chunk_size=90, semantic_embedder=False)
    assert len(chunks) > 1
    assert all(chunk.chunk_type == "table" for chunk in chunks)
    assert all("机构" in chunk.text and "指标" in chunk.text for chunk in chunks)
    assert all(chunk.table_id == "t1" and chunk.cell_range for chunk in chunks)
