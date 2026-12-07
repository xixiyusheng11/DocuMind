from __future__ import annotations

from typing import Protocol

import httpx

from app.core.config import settings


class RerankProvider(Protocol):
    async def rerank(
        self, query: str, documents: list[str], top_n: int
    ) -> list[tuple[int, float]]: ...

    async def aclose(self) -> None: ...


class SiliconFlowReranker:
    """Cross-encoder reranking via SiliconFlow's /rerank endpoint."""

    def __init__(self) -> None:
        self._client = httpx.AsyncClient(
            base_url=settings.embedding_base_url,
            timeout=httpx.Timeout(30.0, connect=10.0),
            trust_env=settings.use_system_proxy,
        )

    async def rerank(
        self, query: str, documents: list[str], top_n: int
    ) -> list[tuple[int, float]]:
        if not settings.embedding_api_key:
            raise RuntimeError("EMBEDDING_API_KEY is not configured")
        if not documents:
            return []

        response = await self._client.post(
            "/rerank",
            headers={"Authorization": f"Bearer {settings.embedding_api_key}"},
            json={
                "model": settings.rerank_model,
                "query": query,
                "documents": documents,
                "top_n": top_n,
                "return_documents": False,
            },
        )
        response.raise_for_status()
        results = response.json()["results"]
        return [
            (int(item["index"]), float(item["relevance_score"])) for item in results
        ]

    async def aclose(self) -> None:
        await self._client.aclose()


_shared_reranker: SiliconFlowReranker | None = None


def get_reranker() -> RerankProvider:
    """Return a process-wide reranker so HTTP/TLS connections are reused."""
    global _shared_reranker
    if _shared_reranker is None:
        _shared_reranker = SiliconFlowReranker()
    return _shared_reranker


async def close_reranker() -> None:
    global _shared_reranker
    if _shared_reranker is not None:
        await _shared_reranker.aclose()
        _shared_reranker = None
