from uuid import UUID

from arq.connections import ArqRedis
from fastapi import APIRouter, Depends, File, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_arq, get_current_user, rate_limiter
from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError
from app.db.models import Document, DocumentStatus, User
from app.db.session import get_session
from app.schemas.document import DocumentOut
from app.services import documents as documents_service
from app.services import kb as kb_service

router = APIRouter(prefix="/kbs/{kb_id}/documents", tags=["文档"])

_upload_rate_limit = rate_limiter(
    "upload", settings.upload_rate_limit_per_hour, 3600
)


@router.post(
    "",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    summary="上传文档",
)
async def upload_document(
    kb_id: UUID,
    response: Response,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
    arq: ArqRedis | None = Depends(get_arq),
    _rate_limit: None = Depends(_upload_rate_limit),
) -> Document:
    kb = await kb_service.get_owned_kb(session, kb_id, current_user.id)
    document, created = await documents_service.create_document(session, kb, file)
    if not created:
        # Deduplicated upload: return the existing document with 200.
        response.status_code = status.HTTP_200_OK

    if document.status == DocumentStatus.PENDING:
        if arq is None:
            await documents_service.mark_failed(
                session, document, "入库队列不可用"
            )
            raise ServiceUnavailableError("入库队列不可用")
        try:
            await arq.enqueue_job(
                "ingest_document",
                str(document.id),
                _job_id=f"ingest:{document.id}",
            )
        except Exception as exc:
            await documents_service.mark_failed(
                session, document, "入库任务投递失败"
            )
            raise ServiceUnavailableError("入库任务投递失败") from exc

    return document


@router.get("", response_model=list[DocumentOut], summary="文档列表")
async def list_documents(
    kb_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[Document]:
    await kb_service.get_owned_kb(session, kb_id, current_user.id)
    return list(await documents_service.list_documents(session, kb_id))


@router.get("/{document_id}", response_model=DocumentOut, summary="文档详情")
async def get_document(
    kb_id: UUID,
    document_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Document:
    await kb_service.get_owned_kb(session, kb_id, current_user.id)
    return await documents_service.get_document(session, kb_id, document_id)


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除文档",
)
async def delete_document(
    kb_id: UUID,
    document_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await kb_service.get_owned_kb(session, kb_id, current_user.id)
    document = await documents_service.get_document(session, kb_id, document_id)
    await documents_service.delete_document(session, document)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
