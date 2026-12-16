import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr,  EmailStr, StringConstraints
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert

from backend.config import settings
from backend.database import get_db
from backend.models import LoginSession, Organisation, User
from backend.security import hash_password, verify_password

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])

COOKIE_NAME = "supportdesk_session"
Db = Annotated[Session, Depends(get_db)]

# Unknown accounts still undergo password verification.
DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: SecretStr = Field(min_length=1, max_length=1024)


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organisation_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    email: EmailStr
    password: SecretStr = Field(min_length=12, max_length=1024)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    is_demo: bool = False
    id: int
    organisation_id: int
    email: str
    role: str


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def get_current_user(
    db: Db,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
) -> User:
    if token is None or len(token) != 43:
        raise HTTPException(status_code=401, detail="Not authenticated")

    now = datetime.now(UTC)
    user = db.execute(
        select(User)
        .join(LoginSession, LoginSession.user_id == User.id)
        .join(Organisation, Organisation.id == User.organisation_id)
        .where(
            LoginSession.token_hash == hash_token(token),
            LoginSession.expires_at > now,
            or_(
                Organisation.demo_expires_at.is_(None),
                Organisation.demo_expires_at > now,
            ),
        )
    ).scalar_one_or_none()

    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def create_login_session(
    db: Session,
    response: Response,
    user: User,
    previous_token: str | None,
    *,
    deadline: datetime | None = None,
) -> None:
    now = datetime.now(UTC)
    expires_at = now + timedelta(seconds=settings.session_lifetime_seconds)

    if deadline is not None:
        expires_at = min(expires_at, deadline)

    if expires_at <= now:
        raise HTTPException(status_code=401, detail="Sandbox has expired")

    if previous_token is not None:
        db.execute(
            delete(LoginSession).where(
                LoginSession.token_hash == hash_token(previous_token)
            )
        )

    new_token = secrets.token_urlsafe(32)
    db.add(
        LoginSession(
            token_hash=hash_token(new_token),
            user_id=user.id,
            expires_at=expires_at,
        )
    )

    response.set_cookie(
        key=COOKIE_NAME,
        value=new_token,
        max_age=int((expires_at - now).total_seconds()),
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
        path="/",
    )


@router.get("/registration-status")
def registration_status() -> dict[str, bool]:
    return {"enabled": settings.registration_enabled}


@router.post("/register", response_model=UserResponse, status_code=201)
def register(request: RegisterRequest, db: Db):
    if not settings.registration_enabled:
        raise HTTPException(status_code=404, detail="Registration unavailable")

    organisation = Organisation(name=request.organisation_name)
    db.add(organisation)
    db.flush()

    user = db.scalar(
        insert(User)
        .values(
            organisation_id=organisation.id,
            email=request.email.lower(),
            password_hash=hash_password(request.password.get_secret_value()),
            role="admin",
        )
        .on_conflict_do_nothing(index_elements=[User.email])
        .returning(User)
    )
    if user is None:
        db.rollback()
        raise HTTPException(status_code=409, detail="Account already exists")

    result = UserResponse.model_validate(user)
    db.commit()
    return result


@router.post("/login", response_model=UserResponse)
def login(
    credentials: LoginRequest,
    response: Response,
    db: Db,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
):
    email = credentials.email.strip().lower()

    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()

    stored_hash = user.password_hash if user is not None else DUMMY_PASSWORD_HASH

    password_valid = verify_password(
        credentials.password.get_secret_value(),
        stored_hash,
    )

    if user is None or not password_valid:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
        )

    deadline = db.scalar(
        select(Organisation.demo_expires_at).where(
            Organisation.id == user.organisation_id
        )
    )
    create_login_session(db, response, user, token, deadline=deadline)
    db.commit()

    return UserResponse.model_validate(user).model_copy(
        update={"is_demo": deadline is not None},
    )


@router.get("/me", response_model=UserResponse)
def me(user: CurrentUser, db: Db):
    deadline = db.scalar(
        select(Organisation.demo_expires_at).where(
            Organisation.id == user.organisation_id
        )
    )
    return UserResponse.model_validate(user).model_copy(
        update={"is_demo": deadline is not None},
    )


@router.post("/logout", status_code=204)
def logout(
    db: Db,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
):
    if token is not None:
        db.execute(
            delete(LoginSession).where(LoginSession.token_hash == hash_token(token))
        )
        db.commit()

    response = Response(status_code=204)
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )

    return response
