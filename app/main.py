import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import redis.asyncio as aioredis
import structlog
from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from prometheus_fastapi_instrumentator import Instrumentator
from sqlalchemy import text

from app.api.router import api_router
from app.api.routes.health import router as health_router
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.logging import setup_logging
from app.core.validation import validation_exception_handler
from app.db.session import SessionLocal, engine
from app.providers.embeddings import close_embedding_provider
from app.providers.llm import close_chat_provider
from app.providers.rerank import close_reranker

logger = structlog.get_logger(__name__)
STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.redis = aioredis.from_url(settings.redis_url, decode_responses=True)

    try:
        app.state.arq = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    except Exception:
        # The API can still serve reads; uploads will return 503 until Redis is back.
        logger.exception("arq.pool_unavailable")
        app.state.arq = None

    try:
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception:
        logger.exception("db.warmup_failed")

    try:
        yield
    finally:
        if app.state.arq is not None:
            await app.state.arq.aclose()
        await app.state.redis.aclose()
        await close_chat_provider()
        await close_reranker()
        await close_embedding_provider()
        await engine.dispose()


def create_app() -> FastAPI:
    setup_logging()
    app = FastAPI(
        title="DocuMind 知识库服务",
        description="多租户 RAG 知识库后端：文档入库、混合检索、流式问答。",
        version="0.1.0",
        lifespan=lifespan,
        openapi_tags=[
            {"name": "认证", "description": "注册、登录与当前用户"},
            {"name": "知识库", "description": "知识库的创建、查询、更新与删除"},
            {"name": "文档", "description": "文档上传、状态查询与删除"},
            {"name": "检索", "description": "混合检索调试接口"},
            {"name": "问答", "description": "SSE 流式问答"},
            {"name": "会话", "description": "会话与消息历史"},
            {"name": "健康检查", "description": "存活与就绪探针"},
        ],
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        structlog.contextvars.bind_contextvars(request_id=request_id)
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.clear_contextvars()
        response.headers["X-Request-ID"] = request_id
        return response

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code},
        )

    app.add_exception_handler(RequestValidationError, validation_exception_handler)

    app.include_router(health_router)
    app.include_router(api_router, prefix=settings.api_prefix)

    app.mount("/ui", StaticFiles(directory=STATIC_DIR, html=True), name="ui")

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse(url="/ui/")

    Instrumentator(excluded_handlers=["/metrics"]).instrument(app).expose(
        app, endpoint="/metrics", include_in_schema=False
    )
    return app


app = create_app()
