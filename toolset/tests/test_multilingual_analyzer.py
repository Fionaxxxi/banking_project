from retrieval.english_analyzer import EnglishAnalyzer


def test_chinese_and_english_terms_are_both_indexed():
    terms = EnglishAnalyzer().analyze("证据门检查 ToolExecutor 的 API 结果")
    assert "证据" in terms
    assert "据门" in terms
    assert "tool" in terms and "executor" in terms
    assert "api" in terms


def test_structured_identifiers_are_distinct_beyond_their_component_words():
    analyzer=EnglishAnalyzer()
    first=analyzer.analyze('Rule RULE_X_v001 tolerance')
    second=analyzer.analyze('Rule RULE_X_v002 tolerance')
    assert 'identifier:rule_x_v001' in first
    assert 'identifier:rule_x_v001' not in second
    assert 'identifier:rule_x_v002' in second
