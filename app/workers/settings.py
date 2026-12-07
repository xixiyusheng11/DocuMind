from arq.connections import RedisSettings
from prometheus_client import start_http_server

from app.core.config import settings
from app.providers.embeddings import SiliconFlowEmbeddingProvider
from app.workers.tasks import ingest_document


async def startup(ctx: dict) -> None:
    # Expose ingestion metrics on a separate port so Prometheus can scrape them.
    start_http_server(settings.worker_metrics_port)
    ctx["embedding_provider"] = SiliconFlowEmbeddingProvider()


async def shutdown(ctx: dict) -> None:
    provider = ctx.get("embedding_provider")
    if provider is not None:
        await provider.aclose()


class WorkerSettings:
    functions = [ingest_document]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = 4
    job_timeout = 300
    # Results are not needed; allowing job ids to be reused enables re-ingestion.
    keep_result = 0
