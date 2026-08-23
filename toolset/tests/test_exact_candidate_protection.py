import json

from tool_layer.search_tool import SearchTool


class Backend:
    def search(self, query, top_k, mode, filters):
        return [
            {
                "doc_id": "ecb",
                "chunk_id": "exact",
                "chunk_index": 29,
                "chunk_text": "The liquidity coverage ratio was 157% and the net stable funding ratio was 126%.",
                "score": 0.8,
            },
            {
                "doc_id": "ecb",
                "chunk_id": "generic",
                "chunk_index": 15,
                "chunk_text": "The liquidity coverage ratio was robust.",
                "score": 0.9,
            },
        ]


class DroppingReranker:
    model_id = "test"

    def rerank(self, query, candidates, top_n):
        return [item for item in candidates if item["chunk_id"] != "exact"]


def test_search_tool_preserves_candidate_matching_requested_financial_acronyms(tmp_path):
    tool = SearchTool(
        backend=Backend(),
        documents_dir=str(tmp_path),
        reranker=DroppingReranker(),
        rerank_top_n=10,
        rerank_modes={"hybrid"},
    )

    results = tool.search("According to ECB, what are the LCR and NSFR?", top_k=2, mode="hybrid")

    assert results[0]["chunk_id"] == "exact"
    assert {item["chunk_id"] for item in results} == {"exact", "generic"}

def test_explicit_source_acronym_scopes_to_matching_document(tmp_path):
    (tmp_path / "ecb-report.json").write_text(
        json.dumps({"title": "ECB Annual Report 2025"}), encoding="utf-8"
    )
    (tmp_path / "bis-report.json").write_text(
        json.dumps({"title": "Basel III Monitoring Report"}), encoding="utf-8"
    )
    tool = SearchTool(documents_dir=str(tmp_path), backend=Backend())

    filters = tool._apply_explicit_source_scope(
        "根据ECB报告说明LCR和NSFR", {}
    )

    assert filters == {"doc_ids": ["ecb-report"]}

def test_financial_acronyms_expand_when_adjacent_to_chinese():
    expanded = SearchTool._expand_financial_acronyms(
        "重要机构的LCR和NSFR分别是多少"
    )

    assert "liquidity coverage ratio" in expanded
    assert "net stable funding ratio" in expanded
