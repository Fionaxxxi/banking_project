from retrieval.reranker import EmbeddingReranker


def test_embedding_reranker_protects_exact_financial_acronyms(monkeypatch):
    monkeypatch.setattr(
        "pipeline.embedder.embed_texts",
        lambda texts: [[1.0, 0.0] for _ in texts],
    )
    candidates = [
        {"chunk_text": "Liquidity coverage information", "score": 0.9},
        {
            "chunk_text": "The LCR was 157% and the NSFR was 126%.",
            "score": 0.7,
        },
    ]

    ranked = EmbeddingReranker().rerank(
        "What are the LCR and NSFR?", candidates, top_n=2
    )

    assert ranked[0]["chunk_text"].startswith("The LCR")
    assert ranked[0]["rerank_score"] > ranked[1]["rerank_score"]
