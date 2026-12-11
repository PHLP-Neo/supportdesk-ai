from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from backend.auth import CurrentUser, Db
from backend.models import Comment, Ticket, User

from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/tickets", tags=["tickets"])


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
):
    statement = (
        visible_tickets(user)
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .offset(offset)
        .limit(limit)
    )

    return db.scalars(statement).all()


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
