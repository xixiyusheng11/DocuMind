from uuid import UUID

import jwt
import structlog
from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import RateLimitError, UnauthorizedError
from app.core.metrics import RATE_LIMITED
from app.core.security import decode_token
from app.db.models import User
from app.db.session import get_session
from app.services.rate_limit import check_rate_limit

logger = structlog.get_logger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)


async def get_arq(request: Request) -> ArqRedis | None:
    """Return the ARQ pool, lazily reconnecting if Redis was down at startup."""
    pool = getattr(request.app.state, "arq", None)
    if pool is not None:
        return pool
    try:
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    except Exception:
        logger.warning("arq.pool_reconnect_failed", exc_info=True)
        return None
    request.app.state.arq = pool
    return pool


def get_redis(request: Request) -> Redis | None:
    return getattr(request.app.state, "redis", None)


def ip_rate_limiter(scope: str, limit: int, window_seconds: int):
    """Build a FastAPI dependency enforcing a per-client-IP sliding window."""

    async def dependency(request: Request) -> None:
        if not settings.rate_limit_enabled:
            return
        client = getattr(request.app.state, "redis", None)
        if client is None:
            return
        host = request.client.host if request.client else "unknown"
        try:
            allowed = await check_rate_limit(
                client, f"rl:ip:{scope}:{host}", limit, window_seconds
            )
        except Exception:
            logger.warning("rate_limit.check_failed", scope=scope, exc_info=True)
            return
        if not allowed:
            RATE_LIMITED.labels(scope=scope).inc()
            raise RateLimitError("请求过于频繁，请稍后再试")

    return dependency


def rate_limiter(scope: str, limit: int, window_seconds: int):
    """Build a FastAPI dependency enforcing a per-user sliding window."""

    async def dependency(
        request: Request,
        current_user: User = Depends(get_current_user),
    ) -> None:
        if not settings.rate_limit_enabled:
            return
        client = getattr(request.app.state, "redis", None)
        if client is None:
            return
        try:
            allowed = await check_rate_limit(
                client, f"rl:{scope}:{current_user.id}", limit, window_seconds
            )
        except Exception:
            # Fail open: Redis outages must not take down chat/upload.
            logger.warning("rate_limit.check_failed", scope=scope, exc_info=True)
            return
        if not allowed:
            RATE_LIMITED.labels(scope=scope).inc()
            raise RateLimitError("请求过于频繁，请稍后再试")

    return dependency


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_session),
) -> User:
    if credentials is None:
        raise UnauthorizedError("未登录")

    try:
        payload = decode_token(credentials.credentials)
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Token 无效或已过期") from exc

    if payload.get("type") != "access":
        raise UnauthorizedError("Token 类型无效")

    try:
        user_id = UUID(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise UnauthorizedError("Token 主体无效") from exc

    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("用户不存在或已停用")
    return user
