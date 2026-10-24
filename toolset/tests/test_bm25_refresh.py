import json
from retrieval.bm25_index import BM25Index
from tool_layer.search_tool import SearchTool


def test_existing_search_tool_observes_newly_published_lexical_index(tmp_path):
    docs=tmp_path/'docs';docs.mkdir();index_path=tmp_path/'index.pkl'
    def write(doc_id,text):
        (docs/(doc_id+'.json')).write_text(json.dumps({'title':doc_id,'chunks':[{'index':0,'chunk_id':doc_id+'-c','text':text}]}),encoding='utf8')
        index=BM25Index();index.build_from_documents(str(docs));index.save(str(index_path))
    write('first','old indexed material')
    tool=SearchTool(documents_dir=str(docs),bm25_path=str(index_path),backend=object())
    assert tool.bm25_index.chunk_count==1
    write('second','freshly uploaded exact identifier RULE_X_v001')
    assert tool.bm25_index.chunk_count==2
    assert not list(tmp_path.glob('*.tmp'))
    second_tool=SearchTool(documents_dir=str(docs),bm25_path=str(index_path),backend=object())
    assert second_tool.bm25_index is tool.bm25_index
