import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, EmailStr
from pydantic import Field, SecretStr
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from backend.auth import UserResponse
from backend.models import User
from backend.security import hash_password
from backend.auth import CurrentUser, Db, hash_token
from backend.models import Organisation, OrganisationInvitation

router = APIRouter(prefix="/api/v1/auth/invitations", tags=["invitations"])


class InvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: Literal["customer", "agent"] = "customer"


class InvitationResponse(BaseModel):
    email: str
    role: str
    token: str
    expires_at: datetime


@router.post("", response_model=InvitationResponse, status_code=201)
def create_invitation(
    request: InvitationRequest,
    response: Response,
    user: CurrentUser,
    db: Db,
):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    organisation = db.get(Organisation, user.organisation_id)
    if organisation is None or organisation.demo_expires_at is not None:
        raise HTTPException(
            status_code=403, detail="Invitations require a permanent organisation"
        )

    token = secrets.token_urlsafe(32)
    invitation = OrganisationInvitation(
        organisation_id=user.organisation_id,
        created_by_id=user.id,
        email=request.email.lower(),
        role=request.role,
        token_hash=hash_token(token),
        expires_at=datetime.now(UTC) + timedelta(hours=48),
    )
    db.add(invitation)
    db.commit()

    response.headers["Cache-Control"] = "no-store"
    return InvitationResponse(
        email=invitation.email,
        role=invitation.role,
        token=token,
        expires_at=invitation.expires_at,
    )


class AcceptInvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr = Field(min_length=43, max_length=43)
    password: SecretStr = Field(min_length=12, max_length=1024)


@router.post("/accept", response_model=UserResponse, status_code=201)
def accept_invitation(request: AcceptInvitationRequest, db: Db):
    invitation = db.scalar(
        select(OrganisationInvitation)
        .where(
            OrganisationInvitation.token_hash
            == hash_token(request.token.get_secret_value())
        )
        .with_for_update()
    )
    now = datetime.now(UTC)
    if (
        invitation is None
        or invitation.accepted_at is not None
        or invitation.expires_at <= now
    ):
        raise HTTPException(status_code=400, detail="Invalid or expired invitation")

    user = db.scalar(
        insert(User)
        .values(
            organisation_id=invitation.organisation_id,
            email=invitation.email,
            role=invitation.role,
            password_hash=hash_password(request.password.get_secret_value()),
        )
        .on_conflict_do_nothing(index_elements=[User.email])
        .returning(User)
    )
    if user is None:
        raise HTTPException(status_code=409, detail="Account already exists")

    invitation.accepted_at = now
    result = UserResponse.model_validate(user)
    db.commit()
    return result
