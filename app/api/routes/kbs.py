from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import KnowledgeBase, User
from app.db.session import get_session
from app.schemas.kb import KBCreate, KBOut, KBUpdate
from app.services import kb as kb_service

router = APIRouter(prefix="/kbs", tags=["knowledge-bases"])


@router.post("", response_model=KBOut, status_code=status.HTTP_201_CREATED)
async def create_kb(
    payload: KBCreate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> KnowledgeBase:
    return await kb_service.create_kb(session, current_user.id, payload)


@router.get("", response_model=list[KBOut])
async def list_kbs(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[KnowledgeBase]:
    return list(await kb_service.list_kbs(session, current_user.id))


@router.get("/{kb_id}", response_model=KBOut)
async def get_kb(
    kb_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> KnowledgeBase:
    return await kb_service.get_owned_kb(session, kb_id, current_user.id)


@router.patch("/{kb_id}", response_model=KBOut)
async def update_kb(
    kb_id: UUID,
    payload: KBUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> KnowledgeBase:
    kb = await kb_service.get_owned_kb(session, kb_id, current_user.id)
    return await kb_service.update_kb(session, kb, payload)


@router.delete("/{kb_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_kb(
    kb_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    kb = await kb_service.get_owned_kb(session, kb_id, current_user.id)
    await kb_service.delete_kb(session, kb)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
