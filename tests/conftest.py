import asyncio
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import asyncpg
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.deps import get_arq
from app.core.config import settings
from app.db.base import Base
from app.db.session import get_session
from app.main import app

TEST_DB_NAME = "documind_test"
_DB_BASE = settings.database_url.rsplit("/", 1)[0]
TEST_DATABASE_URL = f"{_DB_BASE}/{TEST_DB_NAME}"
ADMIN_DATABASE_URL = f"{_DB_BASE}/postgres"


def integration_enabled() -> bool:
    return os.getenv("RUN_INTEGRATION") == "1"


def _asyncpg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://")


async def _ensure_test_database() -> None:
    connection = await asyncpg.connect(_asyncpg_dsn(ADMIN_DATABASE_URL))
    try:
        exists = await connection.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", TEST_DB_NAME
        )
        if not exists:
            await connection.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    finally:
        await connection.close()


@pytest.fixture(scope="session", autouse=True)
def _prepare_test_database() -> None:
    if not integration_enabled():
        return
    asyncio.run(_ensure_test_database())


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    if not integration_enabled():
        pytest.skip("set RUN_INTEGRATION=1 to run database integration tests")

    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await connection.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def sessionmaker(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class FakeArq:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, tuple, dict]] = []

    async def enqueue_job(self, name: str, *args, **kwargs) -> None:
        self.jobs.append((name, args, kwargs))


@dataclass
class ApiHarness:
    http: AsyncClient
    arq: FakeArq = field(default_factory=FakeArq)


@pytest_asyncio.fixture
async def api(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[ApiHarness]:
    async def override_get_session() -> AsyncIterator[AsyncSession]:
        async with sessionmaker() as session:
            yield session

    harness = ApiHarness(
        http=AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    )
    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_arq] = lambda: harness.arq

    async with harness.http:
        yield harness
    app.dependency_overrides.clear()
