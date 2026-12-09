from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_redis, rate_limiter
from app.core.config import settings
from app.db.models import Message, MessageRole, User
from app.db.session import get_session
from app.schemas.chat import ChatRequest
from app.services import chat as chat_service
from app.services import kb as kb_service

router = APIRouter(prefix="/kbs/{kb_id}/chat", tags=["问答"])

_chat_rate_limit = rate_limiter("chat", settings.chat_rate_limit_per_minute, 60)


@router.post("/stream", summary="流式问答（SSE）")
async def stream_chat(
    kb_id: UUID,
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    _rate_limit: None = Depends(_chat_rate_limit),
    cache: Redis | None = Depends(get_redis),
) -> StreamingResponse:
    await kb_service.get_owned_kb(session, kb_id, current_user.id)
    conversation = await chat_service.get_or_create_conversation(
        session, kb_id, current_user.id, payload.conversation_id, payload.message
    )
    prior_messages = await chat_service.get_recent_messages(
        session, conversation.id, settings.chat_history_limit
    )

    session.add(
        Message(
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content=payload.message,
        )
    )
    await session.commit()

    generator = chat_service.stream_answer(
        kb_id=kb_id,
        conversation_id=conversation.id,
        question=payload.message,
        prior_messages=prior_messages,
        cache=cache,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
