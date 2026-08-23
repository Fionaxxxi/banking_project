from agent.schemas.chat import ChatRequest


def test_chat_supports_user_selectable_modes():
    assert ChatRequest(query="普通问题").mode == "chat"
    assert ChatRequest(query="研究问题", mode="deep_research").mode == "deep_research"
