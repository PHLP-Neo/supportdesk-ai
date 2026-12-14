import logging
import hashlib

from datetime import datetime

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.attachment_service import prepare_attachment
from backend.attachment_validation import MAX_FILE_SIZE
from backend.auth import CurrentUser, Db
from backend.models import Attachment, Ticket, Organisation
from backend.storage import StorageSettings, create_storage_client
from backend.tickets import get_visible_ticket, visible_tickets
from urllib.parse import quote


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

    demo_expires_at = db.scalar(
        select(Organisation.demo_expires_at).where(
            Organisation.id == ticket.organisation_id
        )
    )
    if demo_expires_at is not None:
        raise HTTPException(
            status_code=403,
            detail="Uploads are disabled in visitor sandboxes",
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


@router.get(
    "/{ticket_id}/attachments",
    response_model=list[AttachmentResponse],
)
def list_attachments(
    ticket_id: int,
    user: CurrentUser,
    db: Db,
):
    ticket = get_visible_ticket(ticket_id, user, db)

    statement = (
        select(Attachment)
        .where(
            Attachment.organisation_id == user.organisation_id,
            Attachment.ticket_id == ticket.id,
        )
        .order_by(
            Attachment.created_at.asc(),
            Attachment.id.asc(),
        )
    )

    return db.scalars(statement).all()


@router.get(
    "/{ticket_id}/attachments/{attachment_id}/download",
    response_class=Response,
)
def download_attachment(
    ticket_id: int,
    attachment_id: int,
    user: CurrentUser,
    db: Db,
):
    ticket = get_visible_ticket(ticket_id, user, db)

    attachment = db.scalar(
        select(Attachment).where(
            Attachment.id == attachment_id,
            Attachment.ticket_id == ticket.id,
            Attachment.organisation_id == user.organisation_id,
        )
    )

    if attachment is None:
        raise HTTPException(
            status_code=404,
            detail="Attachment not found",
        )

    settings = StorageSettings()
    client = create_storage_client(settings)

    try:
        result = client.get_object(
            Bucket=settings.storage_bucket,
            Key=attachment.object_key,
        )

        with result["Body"] as stream:
            content = stream.read(MAX_FILE_SIZE + 1)

    except (ClientError, BotoCoreError) as exc:
        logger.exception(
            "Failed to retrieve attachment %s",
            attachment.id,
        )

        raise HTTPException(
            status_code=503,
            detail="Attachment storage unavailable",
        ) from exc

    if len(content) != attachment.size_bytes:
        raise HTTPException(
            status_code=502,
            detail="Attachment size mismatch",
        )

    if hashlib.sha256(content).hexdigest() != attachment.sha256:
        logger.error(
            "Checksum mismatch for attachment %s",
            attachment.id,
        )

        raise HTTPException(
            status_code=502,
            detail="Attachment integrity check failed",
        )

    filename = quote(attachment.original_filename, safe="")

    return Response(
        content=content,
        media_type=attachment.content_type,
        headers={
            "Content-Disposition": (f"attachment; filename*=UTF-8''{filename}"),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
