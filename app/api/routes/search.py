from uuid import UUID

from fastapi import APIRouter, Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_redis, rate_limiter
from app.core.config import settings
from app.db.models import User
from app.db.session import get_session
from app.schemas.search import SearchHitOut, SearchRequest
from app.services import kb as kb_service
from app.services.retrieval import retrieve

router = APIRouter(prefix="/kbs/{kb_id}/search", tags=["检索"])

_search_rate_limit = rate_limiter(
    "search", settings.search_rate_limit_per_minute, 60
)


@router.post("", response_model=list[SearchHitOut], summary="混合检索")
async def search_knowledge_base(
    kb_id: UUID,
    payload: SearchRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    _rate_limit: None = Depends(_search_rate_limit),
    cache: Redis | None = Depends(get_redis),
) -> list[SearchHitOut]:
    await kb_service.get_owned_kb(session, kb_id, current_user.id)
    hits = await retrieve(
        session,
        kb_id,
        payload.query,
        limit=payload.top_k,
        cache=cache,
        use_keyword=payload.use_keyword,
        use_rerank=payload.use_rerank,
    )
    return [
        SearchHitOut(
            chunk_id=hit.chunk_id,
            document_id=hit.document_id,
            filename=hit.filename,
            content=hit.content,
            score=hit.score,
            vector_rank=hit.vector_rank,
            keyword_rank=hit.keyword_rank,
        )
        for hit in hits
    ]
