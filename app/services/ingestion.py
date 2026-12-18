from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import structlog
from sqlalchemy import delete, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.metrics import (
    CHUNKS_INGESTED,
    DOCUMENTS_INGESTED,
    INGESTION_DURATION,
)
from app.db.models import Chunk, Document, DocumentStatus
from app.db.session import SessionLocal
from app.providers.embeddings import EmbeddingProvider, get_embedding_provider
from app.services.chunking import split_text
from app.services.extraction import extract_text
from app.services.text_search import to_search_text

logger = structlog.get_logger(__name__)


async def ingest_document(
    document_id: UUID, provider: EmbeddingProvider | None = None
) -> None:
    """Parse, chunk and embed one document. Idempotent: safe to re-run.

    Failures are recorded on the document row rather than retried at the queue
    level; transient embedding errors are retried inside the provider.
    """
    async with SessionLocal() as session:
        document = await session.get(Document, document_id)
        if document is None:
            logger.warning("ingest.document_missing", document_id=str(document_id))
            return
        if document.status == DocumentStatus.READY:
            logger.info("ingest.already_ready", document_id=str(document_id))
            return

        document.status = DocumentStatus.PROCESSING
        document.error_message = None
        await session.commit()

        started = perf_counter()
        # The worker owns the shared provider and closes it on shutdown.
        embedding_provider = provider or get_embedding_provider()
        try:
            chunks = await _extract_and_split(document)
            embeddings = await embedding_provider.embed(chunks)
            await _store_chunks(session, document, chunks, embeddings)
            document.status = DocumentStatus.READY
            document.processed_at = datetime.now(UTC)
            await session.commit()
            DOCUMENTS_INGESTED.labels(status="ready").inc()
            CHUNKS_INGESTED.inc(len(chunks))
            logger.info(
                "ingest.completed", document_id=str(document_id), chunks=len(chunks)
            )
        except Exception as exc:
            await session.rollback()
            await _mark_failed(session, document_id, exc)
            DOCUMENTS_INGESTED.labels(status="failed").inc()
            logger.exception(
                "ingest.failed", document_id=str(document_id), error=str(exc)
            )
        finally:
            INGESTION_DURATION.observe(perf_counter() - started)


async def _extract_and_split(document: Document) -> list[str]:
    text = await asyncio.to_thread(extract_text, Path(document.storage_path))
    chunks = split_text(text, settings.chunk_size, settings.chunk_overlap)
    if not chunks:
        raise ValueError("文档中没有可提取的文本")
    return chunks


async def _store_chunks(
    session: AsyncSession,
    document: Document,
    chunks: list[str],
    embeddings: list[list[float]],
) -> None:
    if len(chunks) != len(embeddings):
        raise ValueError(
            f"分块与向量数量不一致：{len(chunks)} 个分块，{len(embeddings)} 个向量"
        )

    # Delete first so re-ingestion is idempotent.
    await session.execute(delete(Chunk).where(Chunk.document_id == document.id))
    rows = [
        {
            "id": uuid4(),
            "document_id": document.id,
            "kb_id": document.kb_id,
            "chunk_index": index,
            "content": content,
            "content_tokens": to_search_text(content),
            "char_count": len(content),
            "embedding": embedding,
        }
        for index, (content, embedding) in enumerate(zip(chunks, embeddings, strict=True))
    ]
    if rows:
        await session.execute(insert(Chunk), rows)


async def _mark_failed(session: AsyncSession, document_id: UUID, exc: Exception) -> None:
    document = await session.get(Document, document_id)
    if document is None:
        return
    document.status = DocumentStatus.FAILED
    document.error_message = (str(exc) or exc.__class__.__name__)[:2000]
    await session.commit()
