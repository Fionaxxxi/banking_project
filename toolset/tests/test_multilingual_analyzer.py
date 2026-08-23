from retrieval.english_analyzer import EnglishAnalyzer


def test_chinese_and_english_terms_are_both_indexed():
    terms = EnglishAnalyzer().analyze("证据门检查 ToolExecutor 的 API 结果")
    assert "证据" in terms
    assert "据门" in terms
    assert "tool" in terms and "executor" in terms
    assert "api" in terms
