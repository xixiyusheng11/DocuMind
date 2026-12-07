from uuid import UUID

from app.providers.embeddings import EmbeddingProvider
from app.services.ingestion import ingest_document as run_ingestion


async def ingest_document(ctx: dict, document_id: str) -> None:
    provider: EmbeddingProvider | None = ctx.get("embedding_provider")
    await run_ingestion(UUID(document_id), provider)
