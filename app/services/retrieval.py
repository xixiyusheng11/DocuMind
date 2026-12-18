from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from time import perf_counter
from uuid import UUID

import structlog
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.metrics import RETRIEVAL_CACHE, RETRIEVAL_DURATION
from app.db.models import Chunk, Document
from app.providers.embeddings import EmbeddingProvider, get_embedding_provider
from app.providers.rerank import RerankProvider, get_reranker
from app.services.text_search import build_tsquery

logger = structlog.get_logger(__name__)


@dataclass
class SearchHit:
    chunk_id: UUID
    document_id: UUID
    filename: str
    content: str
    score: float = 0.0
    vector_rank: int | None = None
    keyword_rank: int | None = None


def reciprocal_rank_scores(
    rankings: list[list[UUID]], k: int = 60
) -> dict[UUID, float]:
    """Reciprocal Rank Fusion over one ranking per retrieval channel."""
    scores: dict[UUID, float] = {}
    for ranking in rankings:
        for rank, item_id in enumerate(ranking, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
    return scores


async def retrieve(
    session: AsyncSession,
    kb_id: UUID,
    query: str,
    *,
    limit: int | None = None,
    candidates: int | None = None,
    provider: EmbeddingProvider | None = None,
    reranker: RerankProvider | None = None,
    cache: Redis | None = None,
    use_keyword: bool = True,
    use_rerank: bool | None = None,
) -> list[SearchHit]:
    started = perf_counter()
    rerank_enabled = settings.rerank_enabled and use_rerank is not False
    limit = limit or settings.retrieval_top_k
    candidates = candidates or settings.retrieval_candidates
    fusion_limit = settings.rerank_candidates if rerank_enabled else limit
    cache_enabled = cache is not None and settings.retrieval_cache_ttl_seconds > 0
    cache_key = _cache_key(kb_id, query, limit, use_keyword, rerank_enabled)

    try:
        if cache_enabled and cache is not None:
            try:
                cached = await cache.get(cache_key)
                if cached:
                    RETRIEVAL_CACHE.labels(result="hit").inc()
                    logger.info("retrieval.cache_hit", kb_id=str(kb_id))
                    return _deserialize_hits(cached)
                RETRIEVAL_CACHE.labels(result="miss").inc()
            except Exception:
                RETRIEVAL_CACHE.labels(result="error").inc()
                logger.warning("retrieval.cache_read_failed", exc_info=True)

        # Providers are shared and closed by the app/worker lifecycle.
        embedding_provider = provider or get_embedding_provider()
        query_vector = (await embedding_provider.embed([query]))[0]

        vector_rows = await _vector_search(session, kb_id, query_vector, candidates)
        keyword_rows = (
            await _keyword_search(session, kb_id, query, candidates)
            if use_keyword
            else []
        )

        hits = _fuse(vector_rows, keyword_rows, fusion_limit)

        if rerank_enabled and len(hits) > 1:
            result = await _rerank(query, hits, limit, reranker)
        else:
            result = hits[:limit]

        if cache_enabled and cache is not None and result:
            try:
                await cache.set(
                    cache_key,
                    _serialize_hits(result),
                    ex=settings.retrieval_cache_ttl_seconds,
                )
            except Exception:
                logger.warning("retrieval.cache_write_failed", exc_info=True)

        return result
    finally:
        RETRIEVAL_DURATION.observe(perf_counter() - started)


def _cache_key(
    kb_id: UUID,
    query: str,
    limit: int,
    use_keyword: bool,
    rerank_enabled: bool,
) -> str:
    digest = hashlib.sha256(query.encode("utf-8")).hexdigest()
    return (
        f"rag:retrieval:{kb_id}:{limit}:{int(use_keyword)}:"
        f"{int(rerank_enabled)}:{digest}"
    )


def _serialize_hits(hits: list[SearchHit]) -> str:
    return json.dumps(
        [
            {
                "chunk_id": str(hit.chunk_id),
                "document_id": str(hit.document_id),
                "filename": hit.filename,
                "content": hit.content,
                "score": hit.score,
                "vector_rank": hit.vector_rank,
                "keyword_rank": hit.keyword_rank,
            }
            for hit in hits
        ],
        ensure_ascii=False,
    )


def _deserialize_hits(raw: str) -> list[SearchHit]:
    return [
        SearchHit(
            chunk_id=UUID(item["chunk_id"]),
            document_id=UUID(item["document_id"]),
            filename=item["filename"],
            content=item["content"],
            score=float(item["score"]),
            vector_rank=item.get("vector_rank"),
            keyword_rank=item.get("keyword_rank"),
        )
        for item in json.loads(raw)
    ]


# (chunk_id, document_id, content, filename) — avoids loading 1024-dim embeddings.
ChunkRow = tuple[UUID, UUID, str, str]


async def _vector_search(
    session: AsyncSession, kb_id: UUID, query_vector: list[float], limit: int
) -> list[ChunkRow]:
    stmt = (
        select(Chunk.id, Chunk.document_id, Chunk.content, Document.filename)
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.kb_id == kb_id)
        .order_by(Chunk.embedding.cosine_distance(query_vector))
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [
        (chunk_id, document_id, content, filename)
        for chunk_id, document_id, content, filename in rows
    ]


async def _keyword_search(
    session: AsyncSession, kb_id: UUID, query: str, limit: int
) -> list[ChunkRow]:
    tsquery_text = build_tsquery(query)
    if not tsquery_text:
        return []

    tsvector = func.to_tsvector("simple", Chunk.content_tokens)
    tsquery = func.to_tsquery("simple", tsquery_text)
    stmt = (
        select(Chunk.id, Chunk.document_id, Chunk.content, Document.filename)
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.kb_id == kb_id, tsvector.op("@@")(tsquery))
        .order_by(func.ts_rank_cd(tsvector, tsquery).desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    return [
        (chunk_id, document_id, content, filename)
        for chunk_id, document_id, content, filename in rows
    ]


def _fuse(
    vector_rows: list[ChunkRow],
    keyword_rows: list[ChunkRow],
    limit: int,
) -> list[SearchHit]:
    scores = reciprocal_rank_scores(
        [
            [row[0] for row in vector_rows],
            [row[0] for row in keyword_rows],
        ],
        settings.rrf_k,
    )

    hits: dict[UUID, SearchHit] = {}
    for rank, (chunk_id, document_id, content, filename) in enumerate(vector_rows, start=1):
        hits[chunk_id] = SearchHit(
            chunk_id=chunk_id,
            document_id=document_id,
            filename=filename,
            content=content,
            vector_rank=rank,
        )
    for rank, (chunk_id, document_id, content, filename) in enumerate(keyword_rows, start=1):
        if chunk_id in hits:
            hits[chunk_id].keyword_rank = rank
        else:
            hits[chunk_id] = SearchHit(
                chunk_id=chunk_id,
                document_id=document_id,
                filename=filename,
                content=content,
                keyword_rank=rank,
            )

    ordered = sorted(hits.values(), key=lambda hit: scores[hit.chunk_id], reverse=True)
    ordered = ordered[:limit]
    for hit in ordered:
        hit.score = scores[hit.chunk_id]
    return ordered


async def _rerank(
    query: str, hits: list[SearchHit], limit: int, reranker: RerankProvider | None
) -> list[SearchHit]:
    # The shared reranker is closed by the app lifecycle.
    provider = reranker or get_reranker()
    try:
        ranked = await provider.rerank(
            query, [hit.content for hit in hits], top_n=limit
        )
        ordered: list[SearchHit] = []
        for index, score in ranked:
            if 0 <= index < len(hits):
                hit = hits[index]
                hit.score = score
                ordered.append(hit)
        return ordered[:limit] if ordered else hits[:limit]
    except Exception:
        # Reranking is an optimization; degrade to fused ranking on failure.
        logger.warning("retrieval.rerank_failed", exc_info=True)
        return hits[:limit]
