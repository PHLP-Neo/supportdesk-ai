import logging

from datetime import datetime

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.attachment_service import prepare_attachment
from backend.attachment_validation import MAX_FILE_SIZE
from backend.auth import CurrentUser, Db
from backend.models import Attachment, Ticket
from backend.storage import StorageSettings, create_storage_client
from backend.tickets import visible_tickets

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/tickets",
    tags=["attachments"],
)

MAX_ATTACHMENTS_PER_TICKET = 3


class AttachmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: int
    uploaded_by_id: int
    original_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    created_at: datetime


@router.post(
    "/{ticket_id}/attachments",
    response_model=AttachmentResponse,
    status_code=201,
)
def upload_attachment(
    ticket_id: int,
    file: UploadFile,
    user: CurrentUser,
    db: Db,
):
    statement = visible_tickets(user).where(Ticket.id == ticket_id).with_for_update()

    ticket = db.execute(statement).scalar_one_or_none()

    if ticket is None:
        raise HTTPException(
            status_code=404,
            detail="Ticket not found",
        )

    content = file.file.read(MAX_FILE_SIZE + 1)

    try:
        prepared = prepare_attachment(
            organisation_id=ticket.organisation_id,
            ticket_id=ticket.id,
            filename=file.filename or "",
            content_type=file.content_type or "",
            content=content,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    duplicate = db.scalar(
        select(Attachment.id).where(
            Attachment.ticket_id == ticket.id,
            Attachment.sha256 == prepared.sha256,
        )
    )

    if duplicate is not None:
        raise HTTPException(
            status_code=409,
            detail="Duplicate attachment",
        )

    count = db.scalar(
        select(func.count())
        .select_from(Attachment)
        .where(Attachment.ticket_id == ticket.id)
    )

    if count >= MAX_ATTACHMENTS_PER_TICKET:
        raise HTTPException(
            status_code=409,
            detail="Attachment limit reached",
        )

    attachment = Attachment(
        organisation_id=ticket.organisation_id,
        ticket_id=ticket.id,
        uploaded_by_id=user.id,
        original_filename=prepared.original_filename,
        object_key=prepared.object_key,
        content_type=prepared.content_type,
        size_bytes=prepared.size_bytes,
        sha256=prepared.sha256,
    )

    db.add(attachment)
    db.flush()

    settings = StorageSettings()
    client = create_storage_client(settings)

    try:
        client.put_object(
            Bucket=settings.storage_bucket,
            Key=prepared.object_key,
            Body=content,
            ContentType=prepared.content_type,
        )
    except (ClientError, BotoCoreError) as exc:
        db.rollback()

        raise HTTPException(
            status_code=503,
            detail="Attachment storage unavailable",
        ) from exc

    try:
        db.commit()

    except IntegrityError as exc:
        db.rollback()

        try:
            client.delete_object(
                Bucket=settings.storage_bucket,
                Key=prepared.object_key,
            )

        except (ClientError, BotoCoreError):
            logger.exception(
                "Failed to clean up orphaned attachment: %s",
                prepared.object_key,
            )

        raise HTTPException(
            status_code=500,
            detail="Failed to save attachment metadata",
        ) from exc

    except SQLAlchemyError as exc:
        logger.exception(
            "Attachment commit outcome requires reconciliation: %s",
            prepared.object_key,
        )

        db.rollback()

        raise HTTPException(
            status_code=503,
            detail="Attachment status could not be confirmed",
        ) from exc

    db.refresh(attachment)

    return attachment
