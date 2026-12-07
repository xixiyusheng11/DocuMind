import asyncio
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.db.models import Document, KnowledgeBase
from app.schemas.kb import KBCreate, KBUpdate

logger = structlog.get_logger(__name__)


async def create_kb(session: AsyncSession, owner_id: UUID, payload: KBCreate) -> KnowledgeBase:
    kb = KnowledgeBase(owner_id=owner_id, name=payload.name, description=payload.description)
    session.add(kb)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("A knowledge base with this name already exists") from exc
    await session.refresh(kb)
    return kb


async def list_kbs(session: AsyncSession, owner_id: UUID) -> Sequence[KnowledgeBase]:
    result = await session.scalars(
        select(KnowledgeBase)
        .where(KnowledgeBase.owner_id == owner_id)
        .order_by(KnowledgeBase.created_at.desc())
    )
    return result.all()


async def get_owned_kb(session: AsyncSession, kb_id: UUID, owner_id: UUID) -> KnowledgeBase:
    kb = await session.get(KnowledgeBase, kb_id)
    # Return 404 rather than 403 so we do not leak the existence of other tenants' resources.
    if kb is None or kb.owner_id != owner_id:
        raise NotFoundError("Knowledge base not found")
    return kb


async def update_kb(
    session: AsyncSession, kb: KnowledgeBase, payload: KBUpdate
) -> KnowledgeBase:
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(kb, field, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("A knowledge base with this name already exists") from exc
    await session.refresh(kb)
    return kb


async def delete_kb(session: AsyncSession, kb: KnowledgeBase) -> None:
    result = await session.scalars(
        select(Document.storage_path).where(Document.kb_id == kb.id)
    )
    storage_paths = list(result.all())

    await session.delete(kb)
    await session.commit()

    for storage_path in storage_paths:
        try:
            await asyncio.to_thread(Path(storage_path).unlink, missing_ok=True)
        except OSError:
            logger.warning("kb.delete_file_failed", path=storage_path)
