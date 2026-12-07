from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

import aiofiles
import structlog
from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import NotFoundError, PayloadTooLargeError, UnprocessableError
from app.db.models import Document, DocumentStatus, KnowledgeBase

logger = structlog.get_logger(__name__)

ALLOWED_SUFFIXES = {".pdf", ".txt", ".md"}


def _safe_filename(filename: str | None) -> str:
    name = Path(filename or "upload").name.strip()
    return name or "upload"


def storage_path_for(kb_id: UUID, document_id: UUID, suffix: str) -> Path:
    return Path(settings.upload_dir) / str(kb_id) / f"{document_id}{suffix}"


async def create_document(
    session: AsyncSession, kb: KnowledgeBase, upload: UploadFile
) -> tuple[Document, bool]:
    """Persist an upload and return (document, created).

    Identical content (sha256) within a knowledge base is deduplicated:
    completed/in-flight documents are returned as-is, failed ones are reset
    to pending so the caller can enqueue them again.
    """
    filename = _safe_filename(upload.filename)
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        await upload.close()
        raise UnprocessableError("Only .pdf, .txt and .md files are supported")

    content_type = upload.content_type or "application/octet-stream"
    document_id = uuid.uuid4()
    directory = Path(settings.upload_dir) / str(kb.id)
    await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
    tmp_path = directory / f".{document_id}.part"

    digest = hashlib.sha256()
    size = 0
    try:
        async with aiofiles.open(tmp_path, "wb") as fh:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise PayloadTooLargeError(
                        f"File exceeds the {settings.max_upload_bytes} byte limit"
                    )
                digest.update(chunk)
                await fh.write(chunk)
    except Exception:
        await asyncio.to_thread(tmp_path.unlink, missing_ok=True)
        raise
    finally:
        await upload.close()

    if size == 0:
        await asyncio.to_thread(tmp_path.unlink, missing_ok=True)
        raise UnprocessableError("Uploaded file is empty")

    checksum = digest.hexdigest()
    existing = await _find_by_checksum(session, kb.id, checksum)
    if existing is not None:
        await asyncio.to_thread(tmp_path.unlink, missing_ok=True)
        if existing.status == DocumentStatus.FAILED:
            existing.status = DocumentStatus.PENDING
            existing.error_message = None
            await session.commit()
            await session.refresh(existing)
            return existing, False
        return existing, False

    destination = storage_path_for(kb.id, document_id, suffix)
    await asyncio.to_thread(tmp_path.replace, destination)

    document = Document(
        id=document_id,
        kb_id=kb.id,
        filename=filename,
        content_type=content_type,
        size_bytes=size,
        checksum=checksum,
        storage_path=str(destination),
        status=DocumentStatus.PENDING,
    )
    session.add(document)
    try:
        await session.commit()
    except IntegrityError:
        # A concurrent upload of the same content won the unique constraint.
        await session.rollback()
        await asyncio.to_thread(destination.unlink, missing_ok=True)
        existing = await _find_by_checksum(session, kb.id, checksum)
        if existing is None:
            raise
        return existing, False

    await session.refresh(document)
    return document, True


async def _find_by_checksum(
    session: AsyncSession, kb_id: UUID, checksum: str
) -> Document | None:
    return await session.scalar(
        select(Document).where(Document.kb_id == kb_id, Document.checksum == checksum)
    )


async def list_documents(session: AsyncSession, kb_id: UUID) -> Sequence[Document]:
    result = await session.scalars(
        select(Document).where(Document.kb_id == kb_id).order_by(Document.created_at.desc())
    )
    return result.all()


async def get_document(session: AsyncSession, kb_id: UUID, document_id: UUID) -> Document:
    document = await session.get(Document, document_id)
    if document is None or document.kb_id != kb_id:
        raise NotFoundError("Document not found")
    return document


async def delete_document(session: AsyncSession, document: Document) -> None:
    path = Path(document.storage_path)
    await session.delete(document)
    await session.commit()
    try:
        await asyncio.to_thread(path.unlink, missing_ok=True)
    except OSError:
        # A worker may still hold the file on Windows; the row is already gone.
        logger.warning("document.delete_file_failed", path=str(path))


async def mark_failed(session: AsyncSession, document: Document, message: str) -> None:
    document.status = DocumentStatus.FAILED
    document.error_message = message[:2000]
    await session.commit()
