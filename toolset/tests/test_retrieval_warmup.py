import pytest
from tool_layer.search_tool import SearchTool
from retrieval.reranker import CrossEncoderReranker


def test_warmup_loads_local_resources_without_performing_a_search(tmp_path,monkeypatch):
    index=tmp_path/'index.pkl';index.write_bytes(b'placeholder')
    calls=[]
    class Reranker:
        def warmup(self):calls.append('reranker')
    monkeypatch.setattr(SearchTool,'bm25_index',property(lambda self:calls.append('index')))
    monkeypatch.setattr(SearchTool,'execute',lambda *a,**kw:pytest.fail('Readiness must not query user data'))
    tool=SearchTool(documents_dir=str(tmp_path),bm25_path=str(index),reranker=Reranker())
    tool.warmup()
    assert calls==['index','reranker']


def test_warmup_failure_propagates_instead_of_advertising_readiness(tmp_path):
    class Reranker:
        def warmup(self):raise ValueError('asset hash mismatch')
    tool=SearchTool(documents_dir=str(tmp_path),backend=object(),reranker=Reranker())
    with pytest.raises(ValueError,match='asset hash mismatch'):tool.warmup()


def test_cross_encoder_initializes_inference_using_synthetic_text_only():
    calls=[]
    class Model:
        def predict(self,pairs,**kwargs):calls.append((pairs,kwargs))
    reranker=CrossEncoderReranker();reranker._model=Model()
    reranker.warmup()
    assert calls==[([('startup readiness','Local reranker readiness check.')],
                   {'batch_size':1,'show_progress_bar':False,'convert_to_numpy':True})]
