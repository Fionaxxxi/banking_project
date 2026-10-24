import json
from tool_layer.search_tool import SearchTool
from retrieval.bm25_index import BM25Index


def test_lexical_adapter_preserves_indexed_chunk_identifier(tmp_path):
    doc={'title':'Report','chunks':[{'index':0,'chunk_id':'document-version-parser-block-unique','text':'Cash balance 123'}]}
    (tmp_path/'d.json').write_text(json.dumps(doc),encoding='utf8')
    index=BM25Index();index.build_from_documents(str(tmp_path))
    tool=SearchTool(documents_dir=str(tmp_path),backend=object());tool._bm25_index=index
    rows=tool._bm25_search('Cash balance',5,{})
    assert rows[0]['chunk_id']=='document-version-parser-block-unique'
    assert tool._normalize_results(rows,{},0)[0]['chunk_id']=='document-version-parser-block-unique'


def test_vector_adapter_preserves_canonical_identifier(monkeypatch,tmp_path):
    from types import SimpleNamespace
    monkeypatch.setattr('pipeline.embedder.embed_texts',lambda texts:[[1.0,0.0]])
    class VectorStore:
        def search_similar(self,**kwargs):
            return [SimpleNamespace(entity={'doc_id':'d','chunk_id':'canonical-parser-id','chunk_index':0,'chunk_text':'Cash 123'},distance=.9)]
    tool=SearchTool(documents_dir=str(tmp_path),backend=object());tool._milvus_store=VectorStore()
    assert tool._vector_search('Cash',5,{})[0]['chunk_id']=='canonical-parser-id'
