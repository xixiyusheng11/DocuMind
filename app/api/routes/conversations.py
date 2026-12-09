from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.exceptions import NotFoundError
from app.db.models import Conversation, Message, User
from app.db.session import get_session
from app.schemas.chat import ConversationOut, MessageOut
from app.services import kb as kb_service

router = APIRouter(prefix="/kbs/{kb_id}/conversations", tags=["会话"])


@router.get("", response_model=list[ConversationOut], summary="会话列表")
async def list_conversations(
    kb_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[Conversation]:
    await kb_service.get_owned_kb(session, kb_id, current_user.id)
    result = await session.scalars(
        select(Conversation)
        .where(
            Conversation.kb_id == kb_id,
            Conversation.user_id == current_user.id,
        )
        .order_by(Conversation.created_at.desc())
    )
    return list(result.all())


@router.get(
    "/{conversation_id}/messages",
    response_model=list[MessageOut],
    summary="会话消息",
)
async def list_messages(
    kb_id: UUID,
    conversation_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[Message]:
    await kb_service.get_owned_kb(session, kb_id, current_user.id)
    conversation = await session.get(Conversation, conversation_id)
    if (
        conversation is None
        or conversation.kb_id != kb_id
        or conversation.user_id != current_user.id
    ):
        raise NotFoundError("会话不存在")

    result = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc())
    )
    return list(result.all())
