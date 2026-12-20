from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, select, update

from backend.auth import CurrentUser, Db
from backend.models import Comment, LoginSession, Ticket, User

router = APIRouter(prefix="/api/v1/accounts", tags=["accounts"])


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    role: str


@router.get("", response_model=list[AccountResponse])
def list_accounts(
    user: CurrentUser,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    statement = (
        select(User)
        .where(User.organisation_id == user.organisation_id)
        .order_by(User.email, User.id)
        .limit(limit)
        .offset(offset)
    )
    return db.scalars(statement).all()


class AccountRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["customer", "agent"]


@router.patch("/{account_id}/role", response_model=AccountResponse)
def change_account_role(
    account_id: Annotated[int, Path(gt=0)],
    payload: AccountRoleUpdate,
    user: CurrentUser,
    db: Db,
):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    account = db.scalar(
        select(User)
        .where(User.id == account_id, User.organisation_id == user.organisation_id)
        .with_for_update()
    )
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if account.role == "admin":
        raise HTTPException(
            status_code=409, detail="Administrator roles cannot be changed"
        )
    if account.role == payload.role:
        return account

    if payload.role == "customer":
        assigned_ticket = db.scalar(
            select(Ticket.id)
            .where(
                Ticket.organisation_id == account.organisation_id,
                Ticket.assigned_to_id == account.id,
            )
            .limit(1)
        )
        if assigned_ticket is not None:
            raise HTTPException(
                status_code=409, detail="Reassign this agent's tickets first"
            )

    db.execute(
        update(Comment)
        .where(
            Comment.organisation_id == account.organisation_id,
            Comment.author_id == account.id,
            Comment.author_role.is_(None),
        )
        .values(author_role=account.role)
    )
    account.role = payload.role
    db.execute(delete(LoginSession).where(LoginSession.user_id == account.id))
    response = AccountResponse.model_validate(account)
    db.commit()
    return response
