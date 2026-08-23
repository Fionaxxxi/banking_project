from __future__ import annotations

from typing import Literal
from pydantic import BaseModel


class TaskRoute(BaseModel):
    level: Literal["direct", "fast_chat", "standard_chat", "research"]
    needs_clarification: bool = False
    reason: str
    estimated_searches: int = 0
    sensitive: bool = False


class TaskRouter:
    """Cheap deterministic routing before any expensive model call."""

    def route(self, query: str, *, needs_multiple_sources: bool = False, formal_report: bool = False,
              dependencies: bool = False, sensitive: bool = False) -> TaskRoute:
        text = (query or "").strip()
        if not text:
            return TaskRoute(level="direct", needs_clarification=True, reason="empty_query", sensitive=sensitive)
        if formal_report or dependencies or needs_multiple_sources or len(text) >= 180:
            return TaskRoute(level="research", reason="long_or_multi_source_task", estimated_searches=6, sensitive=sensitive)
        if any(mark in text for mark in ("比较", "对比", "优缺点", "总结", "分析")) or len(text) >= 60:
            return TaskRoute(level="standard_chat", reason="multi_part_or_synthesis", estimated_searches=2, sensitive=sensitive)
        if any(mark in text for mark in ("天气", "你好", "帮助", "什么是")):
            return TaskRoute(level="direct" if not sensitive else "fast_chat", reason="simple_request", estimated_searches=0 if not sensitive else 1, sensitive=sensitive)
        return TaskRoute(level="fast_chat", reason="single_question", estimated_searches=1, sensitive=sensitive)
