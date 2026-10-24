import json
import tempfile
import unittest
from pathlib import Path

from tool_layer import RetrievalError, RetrievalParameterError, SearchTool


def test_version_metadata_priority_uses_body_not_curated_title():
    rules={'chunk_id':'rules','title':'Validation Workbook v2.7.1 May 2025','chunk_text':'Framework version code: stats; rule IO.01.01.01'}
    note={'chunk_id':'note','chunk_text':'| Validation Workbook 2.7.1 - May 2025 |'}
    assert SearchTool._version_metadata_passages('What version and month appear in the workbook title?',[rules,note])==[note]
    assert SearchTool._version_metadata_passages('What is the rule tolerance margin?',[rules,note])==[]
    assert SearchTool._version_metadata_passages('What version is in the document title?',[rules])==[]
    assert SearchTool._version_metadata_passages('What framework version code applies to rule IO_v0003 in the workbook?',[rules,note])==[]


def test_version_cell_expansion_is_bounded_to_returned_documents(monkeypatch):
    tool=SearchTool.__new__(SearchTool)
    loaded=[]
    def document(did):
        loaded.append(did)
        return {'title':'Curated title v9.9.9','chunks':[
            {'index':0,'chunk_id':'rules','text':'Framework version code stats'},
            {'index':1,'chunk_id':'notes','text':'Source workbook v2.3.4 - June 2025'}]}
    monkeypatch.setattr(tool,'_load_document_meta',document)
    monkeypatch.setattr(tool,'_normalize_results',lambda rows,*args:rows)
    rows=tool._source_version_candidates('What version and month appear in the workbook title?',
        [{'doc_id':'allowed','score':.9,'chunk_text':'Rule body'}])
    assert loaded==['allowed'] and [r['chunk_id'] for r in rows]==['notes']
    assert 'v9.9.9' not in rows[0]['chunk_text']
    assert tool._source_version_candidates('What is the workbook framework version code for IO_v0003?',[])==[]


def test_title_only_version_evidence_guard_preserves_mixed_financial_questions():
    assert SearchTool._is_title_metadata_only_query('What version and month are in the workbook title?')
    assert not SearchTool._is_title_metadata_only_query('What version and revenue appear on the report cover?')
    assert not SearchTool._is_title_metadata_only_query('What framework version code applies to IO_v0003 in this workbook title?')


class FakeBackend:
    def __init__(self):
        self.calls = []

    def search(self, query, top_k, mode, filters=None):
        self.calls.append({"query": query, "top_k": top_k, "mode": mode, "filters": filters})
        return [
            {
                "doc_id": "doc_001",
                "chunk_index": 0,
                "text": "first chunk",
                "score": 3.0,
                "vector_score": 0.9,
                "bm25_score": 0.4,
            },
            {
                "doc_id": "doc_002",
                "chunk_index": 2,
                "chunk_text": "second chunk",
                "chunk_id": "custom_chunk",
                "title": "Inline title",
                "score": 1.0,
                "vector_score": 0.3,
                "bm25_score": 0.8,
                "source_url": "https://example.test/doc",
            },
        ]


class SearchToolTest(unittest.TestCase):
    def test_accepts_all_cp1_modes(self):
        backend = FakeBackend()
        tool = SearchTool(backend=backend)

        tool.search("query", mode="vector")
        tool.search("query", mode="bm25")
        tool.search("query", mode="hybrid")

        self.assertEqual([call["mode"] for call in backend.calls], ["vector", "bm25", "hybrid"])

    def test_returns_agent_contract_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs_dir = Path(tmp)
            (docs_dir / "doc_001.json").write_text(
                json.dumps({"title": "Title doc_001", "source_url": ""}, ensure_ascii=False),
                encoding="utf-8",
            )

            tool = SearchTool(backend=FakeBackend(), documents_dir=str(docs_dir))
            results = tool.search("query", top_k=2, trace_id="trace-test")

        self.assertEqual(results[0]["doc_id"], "doc_001")
        self.assertEqual(results[0]["chunk_id"], "doc_001::chunk_0")
        self.assertEqual(results[0]["chunk_text"], "first chunk")
        self.assertEqual(results[0]["title"], "Title doc_001")
        self.assertEqual(results[0]["source_url"], "")
        self.assertTrue(0.0 <= results[0]["score"] <= 1.0)
        self.assertEqual(results[0]["vector_score"], 0.9)
        self.assertEqual(results[0]["bm25_score"], 0.4)

        self.assertEqual(results[1]["chunk_id"], "custom_chunk")
        self.assertEqual(results[1]["title"], "Inline title")
        self.assertEqual(results[1]["source_url"], "https://example.test/doc")

    def test_empty_retrieval_returns_empty_list(self):
        class EmptyBackend:
            def search(self, *args, **kwargs):
                return []

        self.assertEqual(SearchTool(backend=EmptyBackend()).search("unknown"), [])

    def test_validates_parameters(self):
        tool = SearchTool(backend=FakeBackend())

        with self.assertRaises(RetrievalParameterError):
            tool.search("")
        with self.assertRaises(RetrievalParameterError):
            tool.search("query", top_k=0)
        with self.assertRaises(RetrievalParameterError):
            tool.search("query", mode="dense")

    def test_wraps_backend_failures(self):
        class BrokenBackend:
            def search(self, *args, **kwargs):
                raise RuntimeError("backend down")

        with self.assertRaises(RetrievalError):
            SearchTool(backend=BrokenBackend()).search("query")

    def test_logs_trace_mode_latency_result_count_and_top_scores(self):
        tool = SearchTool(backend=FakeBackend())

        with self.assertLogs("tool_layer.search_tool", level="INFO") as logs:
            tool.search("query", top_k=2, mode="hybrid", trace_id="trace-log")

        line = "\n".join(logs.output)
        self.assertIn("trace_id=trace-log", line)
        self.assertIn("mode=hybrid", line)
        self.assertIn("results=2", line)
        self.assertIn("latency=", line)
        self.assertIn("top_scores=1.0000,0.0000", line)

    def test_min_score_filters_normalized_results(self):
        tool = SearchTool(backend=FakeBackend())
        results = tool.search("query", min_score=0.5)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["doc_id"], "doc_001")

if __name__ == "__main__":
    unittest.main()
