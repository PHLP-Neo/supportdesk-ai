from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from backend.auth import CurrentUser, Db
from backend.models import Ticket, User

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


def visible_tickets(user: User):
    statement = select(Ticket).where(Ticket.organisation_id == user.organisation_id)

    if user.role == "customer":
        statement = statement.where(Ticket.created_by_id == user.id)
    elif user.role not in {"agent", "admin"}:
        raise HTTPException(status_code=403, detail="Access denied")

    return statement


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
    statement = visible_tickets(user).where(Ticket.id == ticket_id)
    ticket = db.execute(statement).scalar_one_or_none()

    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")

    return ticket
