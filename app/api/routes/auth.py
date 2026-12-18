from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, ip_rate_limiter
from app.core.config import settings
from app.core.security import create_access_token
from app.db.models import User
from app.db.session import get_session
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserOut
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["认证"])

_auth_rate_limit = ip_rate_limiter("auth", settings.login_rate_limit_per_minute, 60)


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="用户注册",
)
async def register(
    payload: RegisterRequest,
    session: AsyncSession = Depends(get_session),
    _rate_limit: None = Depends(_auth_rate_limit),
) -> User:
    return await auth_service.register_user(session, payload)


@router.post("/login", response_model=TokenResponse, summary="用户登录")
async def login(
    payload: LoginRequest,
    session: AsyncSession = Depends(get_session),
    _rate_limit: None = Depends(_auth_rate_limit),
) -> TokenResponse:
    user = await auth_service.authenticate_user(session, payload.email, payload.password)
    return TokenResponse(access_token=create_access_token(str(user.id)))


@router.get("/me", response_model=UserOut, summary="当前用户")
async def read_me(current_user: User = Depends(get_current_user)) -> User:
    return current_user
