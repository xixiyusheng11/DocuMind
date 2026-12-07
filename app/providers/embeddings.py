from __future__ import annotations

import asyncio
import hashlib
import math
from typing import Protocol

import httpx

from app.core.config import settings


class EmbeddingProvider(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    async def aclose(self) -> None: ...


class SiliconFlowEmbeddingProvider:
    """OpenAI-compatible embedding client (BGE-M3 by default).

    DeepSeek does not expose an embedding endpoint, so ingestion uses
    SiliconFlow's BGE-M3; the interface allows swapping providers later.
    """

    def __init__(self) -> None:
        self._client = httpx.AsyncClient(
            base_url=settings.embedding_base_url,
            timeout=httpx.Timeout(60.0, connect=10.0),
            trust_env=settings.use_system_proxy,
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not settings.embedding_api_key:
            raise RuntimeError("EMBEDDING_API_KEY is not configured")

        vectors: list[list[float]] = []
        batch_size = settings.embedding_batch_size
        for start in range(0, len(texts), batch_size):
            batch = [text if text.strip() else " " for text in texts[start : start + batch_size]]
            data = await self._embed_batch(batch)
            for item in sorted(data, key=lambda entry: entry["index"]):
                vector = item["embedding"]
                if len(vector) != settings.embedding_dim:
                    raise ValueError(
                        f"Embedding dimension mismatch: expected {settings.embedding_dim}, "
                        f"got {len(vector)} (check EMBEDDING_MODEL / EMBEDDING_DIM)"
                    )
                vectors.append(vector)
        return vectors

    async def _embed_batch(self, batch: list[str]) -> list[dict]:
        headers = {"Authorization": f"Bearer {settings.embedding_api_key}"}
        payload = {"model": settings.embedding_model, "input": batch}
        delay = 1.0
        last_error: Exception | None = None

        for attempt in range(1, 4):
            try:
                response = await self._client.post("/embeddings", json=payload, headers=headers)
            except httpx.HTTPError as exc:
                last_error = exc
            else:
                if response.status_code < 400:
                    return response.json()["data"]
                message = f"Embedding API error {response.status_code}: {response.text[:300]}"
                if response.status_code != 429 and response.status_code < 500:
                    raise RuntimeError(message)
                last_error = RuntimeError(message)

            if attempt < 3:
                await asyncio.sleep(delay)
                delay *= 2

        raise RuntimeError(f"Embedding API failed after retries: {last_error}") from last_error

    async def aclose(self) -> None:
        await self._client.aclose()


class FakeEmbeddingProvider:
    """Deterministic embeddings for unit tests; never touches the network."""

    def __init__(self, dim: int | None = None) -> None:
        self._dim = dim or settings.embedding_dim

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        raw = [(byte / 255.0) - 0.5 for byte in digest]
        vector = (raw * ((self._dim // len(raw)) + 1))[: self._dim]
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    async def aclose(self) -> None:
        return None


_shared_provider: SiliconFlowEmbeddingProvider | None = None


def get_embedding_provider() -> EmbeddingProvider:
    """Return a process-wide provider so HTTP/TLS connections are reused."""
    global _shared_provider
    if _shared_provider is None:
        _shared_provider = SiliconFlowEmbeddingProvider()
    return _shared_provider


async def close_embedding_provider() -> None:
    global _shared_provider
    if _shared_provider is not None:
        await _shared_provider.aclose()
        _shared_provider = None
