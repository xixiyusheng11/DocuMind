from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from uuid import UUID

import structlog
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.metrics import CHAT_ABSTENTIONS, CHAT_COMPLETION, CHAT_FIRST_TOKEN
from app.db.models import Conversation, Message, MessageRole
from app.db.session import SessionLocal
from app.providers.llm import DeepSeekChatProvider
from app.services.retrieval import SearchHit, retrieve

logger = structlog.get_logger(__name__)

SYSTEM_PROMPT = (
    "你是一个严谨的企业知识库助手。只根据用户提供的参考资料回答问题，"
    "不要编造资料中没有的信息。引用资料时使用 [1]、[2] 这样的编号标注。"
    "如果参考资料不足以回答，请明确说明，并建议用户补充哪些信息。"
    "使用与用户相同的语言回答，回答要简洁、准确。"
)


def sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def build_citations(hits: list[SearchHit]) -> list[dict]:
    return [
        {
            "index": index,
            "chunk_id": str(hit.chunk_id),
            "document_id": str(hit.document_id),
            "filename": hit.filename,
            "snippet": hit.content[:300],
            "score": round(hit.score, 6),
        }
        for index, hit in enumerate(hits, start=1)
    ]


def build_context(hits: list[SearchHit]) -> str:
    blocks: list[str] = []
    total = 0
    for index, hit in enumerate(hits, start=1):
        block = f"[{index}] 来源：{hit.filename}\n{hit.content}"
        remaining = settings.chat_max_context_chars - total
        if remaining <= 0:
            break
        if len(block) > remaining:
            blocks.append(block[:remaining])
            break
        blocks.append(block)
        total += len(block) + 2
    return "\n\n".join(blocks)


def build_messages(
    prior_messages: list[dict], question: str, context: str
) -> list[dict]:
    if context:
        user_content = f"参考资料：\n\n{context}\n\n请根据以上资料回答问题：{question}"
    else:
        user_content = f"知识库中没有检索到相关资料。\n\n问题：{question}"

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(prior_messages)
    messages.append({"role": "user", "content": user_content})
    return messages


async def get_or_create_conversation(
    session: AsyncSession,
    kb_id: UUID,
    user_id: UUID,
    conversation_id: UUID | None,
    question: str,
) -> Conversation:
    if conversation_id is not None:
        conversation = await session.get(Conversation, conversation_id)
        if (
            conversation is None
            or conversation.kb_id != kb_id
            or conversation.user_id != user_id
        ):
            raise NotFoundError("Conversation not found")
        return conversation

    conversation = Conversation(
        kb_id=kb_id,
        user_id=user_id,
        title=question.strip()[:60] or "New conversation",
    )
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return conversation


async def get_recent_messages(
    session: AsyncSession, conversation_id: UUID, limit: int
) -> list[dict]:
    result = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    messages = list(result.all())
    messages.reverse()
    return [{"role": message.role.value, "content": message.content} for message in messages]


async def stream_answer(
    kb_id: UUID,
    conversation_id: UUID,
    question: str,
    prior_messages: list[dict],
    cache: Redis | None = None,
) -> AsyncIterator[str]:
    """Yield SSE frames; each frame is flushed to the client immediately."""
    provider = DeepSeekChatProvider()
    started = time.perf_counter()
    yield sse_event("meta", {"conversation_id": str(conversation_id)})

    try:
        async with SessionLocal() as session:
            hits = await retrieve(
                session,
                kb_id,
                question,
                limit=settings.retrieval_top_k,
                cache=cache,
            )
            citations = build_citations(hits)
            if not hits and settings.abstain_when_no_context:
                CHAT_ABSTENTIONS.inc()
                yield sse_event("citations", {"citations": []})
                answer = (
                    "知识库中没有检索到相关资料。请确认文档已上传并完成解析，"
                    "或尝试换个问法。"
                )
                yield sse_event("delta", {"text": answer})
                latency_ms = int((time.perf_counter() - started) * 1000)
                assistant_message = Message(
                    conversation_id=conversation_id,
                    role=MessageRole.ASSISTANT,
                    content=answer,
                    citations=[],
                    latency_ms=latency_ms,
                    prompt_tokens=0,
                    completion_tokens=0,
                )
                session.add(assistant_message)
                await session.commit()
                await session.refresh(assistant_message)
                CHAT_COMPLETION.observe(time.perf_counter() - started)
                yield sse_event(
                    "done",
                    {
                        "message_id": str(assistant_message.id),
                        "conversation_id": str(conversation_id),
                        "latency_ms": latency_ms,
                        "abstained": True,
                        "usage": {"prompt_tokens": 0, "completion_tokens": 0},
                    },
                )
                return

            context = build_context(hits)
            yield sse_event("citations", {"citations": citations})

            chunks: list[str] = []
            prompt_tokens: int | None = None
            completion_tokens: int | None = None
            first_token_sent = False

            prompt = build_messages(prior_messages, question, context)
            async for event in provider.stream_chat(prompt):
                if event["type"] == "delta":
                    if not first_token_sent:
                        CHAT_FIRST_TOKEN.observe(time.perf_counter() - started)
                        first_token_sent = True
                    chunks.append(event["content"])
                    yield sse_event("delta", {"text": event["content"]})
                elif event["type"] == "usage":
                    prompt_tokens = event.get("prompt_tokens")
                    completion_tokens = event.get("completion_tokens")

            answer = "".join(chunks)
            latency_ms = int((time.perf_counter() - started) * 1000)
            assistant_message = Message(
                conversation_id=conversation_id,
                role=MessageRole.ASSISTANT,
                content=answer,
                citations=citations,
                latency_ms=latency_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )
            session.add(assistant_message)
            await session.commit()
            await session.refresh(assistant_message)
            CHAT_COMPLETION.observe(time.perf_counter() - started)

            yield sse_event(
                "done",
                {
                    "message_id": str(assistant_message.id),
                    "conversation_id": str(conversation_id),
                    "latency_ms": latency_ms,
                    "abstained": False,
                    "usage": {
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": completion_tokens,
                    },
                },
            )
    except asyncio.CancelledError:
        logger.info("chat.client_disconnected", conversation_id=str(conversation_id))
        raise
    except Exception as exc:
        logger.exception(
            "chat.stream_failed", conversation_id=str(conversation_id), error=str(exc)
        )
        yield sse_event("error", {"message": "回答生成失败，请稍后重试"})
    finally:
        await provider.aclose()
