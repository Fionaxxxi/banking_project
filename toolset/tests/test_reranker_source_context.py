from retrieval.reranker import CrossEncoderReranker
from tool_layer.registry import _build_default_search_tool, _shared_cross_encoder


def test_pairwise_ranking_receives_original_source_title_without_mutation():
    class Model:
        def predict(self, pairs, **kwargs):
            assert pairs == [('ticker?', 'Source: ISSUER 2024 10K\nCommon shares XYZ NYSE')]
            return [3.0]
    reranker = CrossEncoderReranker()
    reranker._model = Model()
    passage = {'title': 'ISSUER_2024_10K', 'chunk_text': 'Common shares XYZ NYSE', 'chunk_id': 'canonical'}
    result = reranker.rerank('ticker?', [passage], 5)
    assert result[0]['chunk_id'] == 'canonical'
    assert result[0]['score'] > .9
    assert 'score' not in passage


def test_registries_share_model_but_keep_request_state_separate(monkeypatch):
    monkeypatch.setenv('RERANK_PROVIDER', 'cross_encoder')
    monkeypatch.setenv('RERANK_ENABLED', 'true')
    monkeypatch.delenv('RERANK_MODEL_PATH', raising=False)
    monkeypatch.delenv('RERANK_MODEL_MANIFEST', raising=False)
    _shared_cross_encoder.cache_clear()
    first, second = _build_default_search_tool(), _build_default_search_tool()
    assert first is not second
    assert first.reranker is second.reranker
    assert first._document_cache is not second._document_cache
