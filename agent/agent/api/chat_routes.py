from typing import Optional
import asyncio
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from agent.schemas.chat import ChatRequest, ChatResponse
from agent.agent import Agent
from agent.config.settings import settings
from agent.streaming.sse import build_sse_event
from agent.research import ResearchRequest, get_research_application
from agent.authz.context import current_access_context
from agent.authz.store import permission_store

router = APIRouter()


@router.get("/access/documents")
def accessible_documents() -> dict:
    context = current_access_context.get()
    doc_ids = permission_store.allowed_doc_ids_fail_closed(context.user_id, context.tenant_id)
    return {"user_id": context.user_id, "tenant_id": context.tenant_id, "restricted": doc_ids is not None, "doc_ids": sorted(doc_ids or [])}


def get_agent() -> Agent:
    """Dependency provider for Agent."""
    return Agent()


@router.post("/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    agent: Agent = Depends(get_agent),
) -> ChatResponse:
    if request.mode == "deep_research":
        research = get_research_application()
        context = current_access_context.get()
        job = research.create(ResearchRequest(
            query=request.query,
            user_id=context.user_id,
            tenant_id=context.tenant_id,
            source_scope=["local"],
            require_approval=True,
            require_evidence_approval=True,
            require_report_approval=True,
        ))
        return ChatResponse(
            trace_id=job.research_id,
            status="clarification_required",
            answer="研究计划已生成，批准后才会开始检索。",
            message=f"research_id={job.research_id}; awaiting plan approval",
            citations=[],
            retrieval_metrics={"retrieval_mode": "research", "accepted_count": 0, "cited_count": 0},
        )
    return agent.chat(request)


@router.get("/chat/history")
def chat_history(
    limit: int = 50,
    agent: Agent = Depends(get_agent),
) -> list[dict]:
    return agent.get_history(limit)


@router.delete("/chat/memory/{session_id}")
def clear_chat_memory(
    session_id: str,
    agent: Agent = Depends(get_agent),
) -> dict[str, str]:
    """Clears conversation memory for the given session_id."""
    agent.memory.clear(session_id)
    return {"status": "ok", "session_id": session_id}



@router.get("/chat/memory/profile")
def memory_profile(agent: Agent = Depends(get_agent)) -> dict:
    return agent.memory.get_user_profile() if hasattr(agent.memory, "get_user_profile") else {}


@router.get("/chat/memory/facts")
def memory_facts(agent: Agent = Depends(get_agent)) -> list[dict]:
    return agent.memory.list_long_term_facts() if hasattr(agent.memory, "list_long_term_facts") else []


@router.delete("/chat/memory/facts/{fact_id}")
def forget_memory_fact(fact_id: int, agent: Agent = Depends(get_agent)) -> dict:
    removed = agent.memory.forget_fact(fact_id) if hasattr(agent.memory, "forget_fact") else 0
    return {"status": "ok" if removed else "not_found", "fact_id": fact_id}


@router.get("/tools")
def list_available_tools(
    agent: Agent = Depends(get_agent),
) -> list[dict]:
    """Returns public metadata for all tools registered with the Agent."""
    return agent.registry.list_tool_metadata()

@router.post("/chat/stream")
async def chat_stream(
    request: ChatRequest,
    http_request: Request,
    agent: Agent = Depends(get_agent),
) -> StreamingResponse:
    async def event_stream():
        yield build_sse_event("progress", {"stage": "accepted", "message": "请求已接收"})
        task = asyncio.create_task(asyncio.to_thread(agent.chat, request))
        try:
            while not task.done():
                if await http_request.is_disconnected():
                    task.cancel()
                    return
                yield build_sse_event("progress", {"stage": "working", "message": "正在检索、分析并生成回答"})
                await asyncio.sleep(1)
            response = await task
            if response.answer:
                for token in _chunk_answer(response.answer):
                    if await http_request.is_disconnected():
                        return
                    yield build_sse_event("token", {"content": token})
                    await asyncio.sleep(0)

            yield build_sse_event(
                "citations",
                [citation.model_dump() for citation in response.citations],
            )
            yield build_sse_event(
                "done",
                {
                    "trace_id": response.trace_id,
                    "status": response.status,
                    "message": response.message,
                    "citations_count": len(response.citations),
                    "chat_title": response.chat_title,
                    "performance_metrics": response.performance_metrics,
                    "retrieval_metrics": response.retrieval_metrics,
                },
            )
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _chunk_answer(answer: str, chunk_size: int = 24) -> list[str]:
    return [answer[index:index + chunk_size] for index in range(0, len(answer), chunk_size)]


from pydantic import BaseModel
from services.summarizer.topic_summarizer import TopicSummarizer

class SummarizeTopicRequest(BaseModel):
    topic_id: str
    discussion_text: str
    custom_title: Optional[str] = None
    existing_info: Optional[dict] = None

@router.post("/topics/summarize")
def summarize_topic(req: SummarizeTopicRequest):
    """
    Triggers Data Persistence Layer Summarizer Service.
    Generates Title, Description, Soul Cognition (Soul.md), and Content Tags,
    and directly writes artifacts into data-persistence/data/topics/<topic_id>/
    """
    result = TopicSummarizer.summarize_and_persist(
        topic_id=req.topic_id,
        discussion_text=req.discussion_text,
        custom_title=req.custom_title,
        existing_info=req.existing_info
    )
    return result

