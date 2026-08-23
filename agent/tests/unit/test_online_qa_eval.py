import importlib.util
from pathlib import Path


def _module():
    path = Path(__file__).parents[2] / ".." / "deploy" / "online_qa_eval.py"
    spec = importlib.util.spec_from_file_location("online_qa_eval", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_online_qa_quality_score_rewards_citations():
    score, components = _module().score_answer("这是一条足够长的回答，包含明确说明，并且提供了可以复核的完整上下文。", [{"source_url": "doc://1"}], {"required_keywords": [], "min_citations": 1}, "success")
    assert score >= .9
    assert components["citation_score"] == 1
