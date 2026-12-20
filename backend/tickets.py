from datetime import datetime
from typing import Annotated, Literal, Self
from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from sqlalchemy import func, select, update, or_
from backend.auth import CurrentUser, Db
from backend.models import (
    BackgroundJob,
    Comment,
    Organisation,
    Ticket,
    TicketAuditEvent,
    User,
)
from backend.config import settings
from backend.ticket_classifier import ClassifierUnavailable, suggest_category
from backend.knowledge_search import KnowledgeHit, search_knowledge
from backend.reply_draft import (
    DraftProviderUnavailable,
    InvalidDraftResponse,
    ReplyDraft,
    draft_reply,
    generate_draft_text,
)
from backend.jobs import CategorySuggestionResponse, JobStatus
from backend.integrations import RESOLUTION_DESTINATION, resolution_webhook_available

from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/tickets", tags=["tickets"])

TicketStatus = Literal["open", "in_progress", "resolved"]
TicketPriority = Literal["low", "normal", "high", "urgent"]
TicketCategory = Literal["bug", "feature", "question", "documentation"]

STATUS_TRANSITIONS = {
    "open": {"in_progress"},
    "in_progress": {"resolved"},
    "resolved": {"open"},
}


class TicketCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=20000)

    @field_validator("title", "description")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Must not be blank")
        return value


class TicketResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organisation_id: int
    created_by_id: int
    assigned_to_id: int | None
    title: str
    description: str
    category: str | None
    priority: str
    status: str
    version: int
    created_at: datetime
    updated_at: datetime


class TicketKnowledgeSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(min_length=1, max_length=300)
    product_version: str = Field(min_length=1, max_length=100)
    limit: int = Field(default=5, ge=1, le=20)


class TicketAuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organisation_id: int
    ticket_id: int
    actor_id: int
    version_before: int
    version_after: int
    changes: dict
    created_at: datetime


class TicketAssigneeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str


class TicketUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(gt=0)

    assigned_to_id: int | None = Field(default=None, gt=0)

    priority: TicketPriority | None = None

    category: TicketCategory | None = None

    classification_job_id: int | None = Field(default=None, gt=0)

    status: TicketStatus | None = None

    @model_validator(mode="after")
    def validate_update(self) -> Self:
        changed_fields = self.model_fields_set - {"version", "classification_job_id"}

        if self.classification_job_id is not None and "category" not in changed_fields:
            raise ValueError("Provide a category when recording classifier feedback")

        if not changed_fields:
            raise ValueError("Provide at least one field to update")

        for field in ("priority", "status"):
            if field in changed_fields and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")

        return self


class CommentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=20000)
    is_internal: bool = False

    @field_validator("body")
    @classmethod
    def reject_blank_body(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Must not be blank")
        return value


class CommentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organisation_id: int
    ticket_id: int
    author_id: int
    body: str
    is_internal: bool
    created_at: datetime


def visible_tickets(user: User):
    statement = select(Ticket).where(Ticket.organisation_id == user.organisation_id)

    if user.role == "customer":
        statement = statement.where(Ticket.created_by_id == user.id)
    elif user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Access denied")

    return statement


def get_visible_ticket(
    ticket_id: int,
    user: User,
    db: Session,
) -> Ticket:
    statement = visible_tickets(user).where(Ticket.id == ticket_id)
    ticket = db.execute(statement).scalar_one_or_none()

    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")

    return ticket


@router.post("", response_model=TicketResponse, status_code=201)
def create_ticket(ticket: TicketCreate, user: CurrentUser, db: Db):
    stored_ticket = Ticket(
        organisation_id=user.organisation_id,
        created_by_id=user.id,
        title=ticket.title,
        description=ticket.description,
    )

    db.add(stored_ticket)
    db.commit()
    db.refresh(stored_ticket)

    return stored_ticket


@router.get("", response_model=list[TicketResponse])
def list_tickets(
    user: CurrentUser,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    status: TicketStatus | None = None,
    priority: TicketPriority | None = None,
    category: TicketCategory | None = None,
    assigned_to_id: Annotated[int | None, Query(gt=0)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
):
    statement = visible_tickets(user)

    if status is not None:
        statement = statement.where(Ticket.status == status)
    if priority is not None:
        statement = statement.where(Ticket.priority == priority)
    if category is not None:
        statement = statement.where(Ticket.category == category)
    if assigned_to_id is not None:
        statement = statement.where(Ticket.assigned_to_id == assigned_to_id)
    if q and (term := q.strip()):
        statement = statement.where(
            or_(
                Ticket.title.icontains(term, autoescape=True),
                Ticket.description.icontains(term, autoescape=True),
            )
        )

    statement = (
        statement.order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return db.scalars(statement).all()


@router.get("/assignees", response_model=list[TicketAssigneeResponse])
def list_organisation_ticket_assignees(
    user: CurrentUser,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return eligible_ticket_assignees(user, db, offset=offset, limit=limit)


@router.get("/{ticket_id}", response_model=TicketResponse)
def get_ticket(
    ticket_id: Annotated[int, Path(gt=0)],
    user: CurrentUser,
    db: Db,
):
    return get_visible_ticket(ticket_id, user, db)


@router.post(
    "/{ticket_id}/comments",
    response_model=CommentResponse,
    status_code=201,
)
def create_comment(
    ticket_id: Annotated[int, Path(gt=0)],
    comment: CommentCreate,
    user: CurrentUser,
    db: Db,
):
    user = db.scalar(
        select(User)
        .where(User.id == user.id)
        .execution_options(populate_existing=True)
        .with_for_update(read=True)
    )
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    ticket = get_visible_ticket(ticket_id, user, db)

    if comment.is_internal and user.role not in {"agent", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="Only staff can create internal notes",
        )

    stored_comment = Comment(
        organisation_id=ticket.organisation_id,
        ticket_id=ticket.id,
        author_id=user.id,
        body=comment.body,
        is_internal=comment.is_internal,
        author_role=user.role,
    )

    db.add(stored_comment)
    db.commit()
    db.refresh(stored_comment)

    return stored_comment


@router.get(
    "/{ticket_id}/comments",
    response_model=list[CommentResponse],
)
def list_comments(
    ticket_id: Annotated[int, Path(gt=0)],
    user: CurrentUser,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    ticket = get_visible_ticket(ticket_id, user, db)

    statement = select(Comment).where(
        Comment.organisation_id == user.organisation_id,
        Comment.ticket_id == ticket.id,
    )

    if user.role == "customer":
        statement = statement.where(Comment.is_internal.is_(False))

    statement = (
        statement.order_by(Comment.created_at.asc(), Comment.id.asc())
        .offset(offset)
        .limit(limit)
    )

    return db.scalars(statement).all()


@router.patch("/{ticket_id}", response_model=TicketResponse)
def update_ticket(
    ticket_id: Annotated[int, Path(gt=0)],
    payload: TicketUpdate,
    user: CurrentUser,
    db: Db,
):
    ticket = get_visible_ticket(ticket_id, user, db)

    if user.role not in {"agent", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="Only staff can update ticket fields",
        )

    if ticket.version != payload.version:
        raise HTTPException(
            status_code=409,
            detail="Ticket changed. Reload it before updating.",
        )

    updates = payload.model_dump(
            exclude_unset=True,
            exclude={"version", "classification_job_id"},
        )

    classification_feedback = None
    if payload.classification_job_id is not None:
        job = db.scalar(
            select(BackgroundJob).where(
                BackgroundJob.id == payload.classification_job_id,
                BackgroundJob.organisation_id == ticket.organisation_id,
                BackgroundJob.ticket_id == ticket.id,
                BackgroundJob.ticket_version == payload.version,
                BackgroundJob.requested_by_id == user.id,
                BackgroundJob.kind == "ticket.classify",
                BackgroundJob.state == "succeeded",
            )
        )
        if job is None or job.result is None:
            raise HTTPException(
                status_code=409, detail="Category suggestion is unavailable"
            )

        suggested = job.result["category"]
        classification_feedback = {
            "job_id": job.id,
            "model_version": job.result["model_version"],
            "suggested_category": suggested,
            "selected_category": payload.category,
            "outcome": "accepted" if suggested == payload.category else "overridden",
        }

    new_status = updates.get("status", ticket.status)

    if new_status != ticket.status:
        if new_status not in STATUS_TRANSITIONS[ticket.status]:
            raise HTTPException(
                status_code=422,
                detail="Invalid status transition",
            )

    assignee_id = updates.get("assigned_to_id")

    if assignee_id is not None:
        eligible_agent = db.scalar(
            select(User.id)
            .where(
                User.id == assignee_id,
                User.organisation_id == ticket.organisation_id,
                User.role == "agent",
            )
            .with_for_update(read=True)
        )

        if eligible_agent is None:
            raise HTTPException(
                status_code=422,
                detail="Assignee must be an agent in your organisation",
            )

    changes = {}

    for field, value in updates.items():
        previous_value = getattr(ticket, field)

        if previous_value != value:
            changes[field] = {
                "before": previous_value,
                "after": value,
            }

    if not changes and classification_feedback is None:
        raise HTTPException(
            status_code=422,
            detail="No ticket fields would change",
        )

    statement = (
        update(Ticket)
        .where(
            Ticket.id == ticket.id,
            Ticket.organisation_id == user.organisation_id,
            Ticket.version == payload.version,
        )
        .values(
            **updates,
            version=payload.version + 1,
            updated_at=func.now(),
        )
        .execution_options(synchronize_session=False)
    )

    try:
        result = db.execute(statement)

        if result.rowcount != 1:
            raise HTTPException(
                status_code=409,
                detail="Ticket changed. Reload it before updating.",
            )

        db.add(
            TicketAuditEvent(
                organisation_id=ticket.organisation_id,
                ticket_id=ticket.id,
                actor_id=user.id,
                version_before=payload.version,
                version_after=payload.version + 1,
                changes=changes,
                classification_feedback=classification_feedback,
            )
        )

        if (
            changes.get("status", {}).get("after") == "resolved"
            and resolution_webhook_available()
        ):
            destination = db.scalar(
                select(Organisation.resolution_webhook_destination)
                .where(Organisation.id == ticket.organisation_id)
                .with_for_update(read=True)
            )
            if destination == RESOLUTION_DESTINATION:
                db.add(
                    BackgroundJob(
                        organisation_id=ticket.organisation_id,
                        ticket_id=ticket.id,
                        ticket_version=payload.version + 1,
                        kind="ticket.resolved",
                        payload={"status": "resolved", "destination": destination},
                    )
                )

        db.flush()
        db.refresh(ticket)

        response = TicketResponse.model_validate(ticket)

        db.commit()

        return response
    except Exception:
        db.rollback()
        raise


@router.get(
    "/{ticket_id}/history",
    response_model=list[TicketAuditResponse],
)
def list_ticket_history(
    ticket_id: Annotated[int, Path(gt=0)],
    user: CurrentUser,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    ticket = get_visible_ticket(ticket_id, user, db)

    statement = (
        select(TicketAuditEvent)
        .where(
            TicketAuditEvent.organisation_id == user.organisation_id,
            TicketAuditEvent.ticket_id == ticket.id,
        )
        .order_by(TicketAuditEvent.version_after.asc())
        .offset(offset)
        .limit(limit)
    )

    return db.scalars(statement).all()


@router.get(
    "/{ticket_id}/assignees",
    response_model=list[TicketAssigneeResponse],
)
def list_ticket_assignees(
    ticket_id: Annotated[int, Path(gt=0)],
    user: CurrentUser,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    get_visible_ticket(ticket_id, user, db)
    return eligible_ticket_assignees(user, db, offset=offset, limit=limit)


def eligible_ticket_assignees(
    user: User,
    db: Session,
    *,
    offset: int,
    limit: int,
) -> list[User]:

    if user.role not in {"agent", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="Only staff can list eligible assignees",
        )

    statement = (
        select(User)
        .where(
            User.organisation_id == user.organisation_id,
            User.role == "agent",
        )
        .order_by(User.email.asc(), User.id.asc())
        .offset(offset)
        .limit(limit)
    )

    return db.scalars(statement).all()


def enqueue_staff_ticket_job(
    db: Session,
    user: User,
    ticket_id: int,
    *,
    kind: str,
    payload: dict,
) -> JobStatus:
    ticket = get_visible_ticket(ticket_id, user, db)
    if user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Staff access required")

    job = BackgroundJob(
        organisation_id=ticket.organisation_id,
        ticket_id=ticket.id,
        ticket_version=ticket.version,
        kind=kind,
        requested_by_id=user.id,
        payload=payload,
    )
    db.add(job)
    db.flush()

    response = JobStatus.model_validate(job)
    db.commit()
    return response


@router.post(
    "/{ticket_id}/category-suggestion/jobs",
    response_model=JobStatus,
    status_code=202,
)
def queue_ticket_category_suggestion(ticket_id: int, user: CurrentUser, db: Db):
    if not settings.classifier_jobs_enabled:
        raise HTTPException(status_code=404, detail="Classifier jobs unavailable")

    return enqueue_staff_ticket_job(
        db,
        user,
        ticket_id,
        kind="ticket.classify",
        payload={},
    )


@router.post(
    "/{ticket_id}/category-suggestion",
    response_model=CategorySuggestionResponse,
)
def suggest_ticket_category(
    ticket_id: int,
    user: CurrentUser,
    db: Db,
):
    ticket = get_visible_ticket(ticket_id, user, db)

    if user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Staff access required")

    path = settings.classifier_model_path
    if path is None:
        raise HTTPException(status_code=503, detail="Ticket classifier unavailable")

    try:
        category, model_version = suggest_category(
            path,
            ticket.title,
            ticket.description,
        )
    except ClassifierUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="Ticket classifier unavailable",
        ) from exc

    return CategorySuggestionResponse(
        category=category,
        model_version=model_version,
    )


@router.post(
    "/{ticket_id}/knowledge-search",
    response_model=list[KnowledgeHit],
)
def search_ticket_knowledge(
    ticket_id: int,
    request: TicketKnowledgeSearchRequest,
    user: CurrentUser,
    db: Db,
):
    ticket = get_visible_ticket(ticket_id, user, db)

    if user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Staff access required")

    return search_knowledge(
        db,
        organisation_id=ticket.organisation_id,
        product_version=request.product_version,
        query=request.query,
        limit=request.limit,
    )


@router.post(
    "/{ticket_id}/reply-draft/jobs",
    response_model=JobStatus,
    status_code=202,
)
def queue_ticket_reply_draft(
    ticket_id: int,
    request: TicketKnowledgeSearchRequest,
    user: CurrentUser,
    db: Db,
):
    if not settings.draft_jobs_enabled:
        raise HTTPException(status_code=404, detail="Draft jobs unavailable")

    return enqueue_staff_ticket_job(
        db,
        user,
        ticket_id,
        kind="ticket.reply_draft",
        payload=request.model_dump(),
    )


@router.post(
    "/{ticket_id}/reply-draft",
    response_model=ReplyDraft,
)
def suggest_ticket_reply(
    ticket_id: int,
    request: TicketKnowledgeSearchRequest,
    user: CurrentUser,
    db: Db,
):
    ticket = get_visible_ticket(ticket_id, user, db)

    if user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Staff access required")

    hits = search_knowledge(
        db,
        organisation_id=ticket.organisation_id,
        product_version=request.product_version,
        query=request.query,
        limit=min(request.limit, 5),
        include_neighbours=True,
    )

    try:
        return draft_reply(
            title=ticket.title,
            description=ticket.description,
            hits=hits,
            generate=generate_draft_text,
        )
    except DraftProviderUnavailable as exc:
        raise HTTPException(status_code=503, detail="Draft model unavailable") from exc
    except InvalidDraftResponse as exc:
        raise HTTPException(
            status_code=502, detail="Draft model returned an invalid response"
        ) from exc
