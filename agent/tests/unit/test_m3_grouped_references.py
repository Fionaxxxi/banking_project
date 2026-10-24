import pytest
from agent.formatter.answer_formatter import AnswerFormatter
pytestmark=pytest.mark.no_storage

def test_grouped_references_become_real_individual_references():
    formatter=AnswerFormatter()
    assert formatter._normalize_answer_references('Not established [1, 2, 3].',3)=='Not established [1][2][3].'
    assert formatter._normalize_answer_references('Supported [2,2, 1].',2)=='Supported [2][1].'

def test_financial_numeric_brackets_are_preserved():
    assert '[1,234]' in AnswerFormatter()._normalize_answer_references('Amount [1,234] million [1].',2)
