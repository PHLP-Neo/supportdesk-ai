import hashlib
import secrets
import logging

from datetime import UTC, datetime, timedelta
from typing import Annotated
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, BackgroundTasks
from pydantic import BaseModel, ConfigDict, Field, SecretStr,  EmailStr, StringConstraints
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert

from backend.config import settings
from backend.database import get_db
from backend.models import LoginSession, Organisation, User, PendingRegistration
from backend.security import hash_password, verify_password
from backend.registration_mail import send_registration_activation

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])

COOKIE_NAME = "supportdesk_session"
Db = Annotated[Session, Depends(get_db)]

# Unknown accounts still undergo password verification.
DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: SecretStr = Field(min_length=1, max_length=1024)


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


def create_workspace_account(db: Db, organisation_name: str, email: str, password: str):
    organisation = Organisation(name=organisation_name)
    db.add(organisation)
    db.flush()

    user = db.scalar(
        insert(User)
        .values(
            organisation_id=organisation.id,
            email=email,
            password_hash=hash_password(password),
            role="admin",
        )
        .on_conflict_do_nothing(index_elements=[User.email])
        .returning(User)
    )
    if user is None:
        db.rollback()
        raise HTTPException(status_code=409, detail="Account already exists")
    return UserResponse.model_validate(user)


class RegistrationEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organisation_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    email: EmailStr


def deliver_activation(email: str, token: str) -> None:
    try:
        send_registration_activation(email, token)
    except Exception as error:
        logging.getLogger(__name__).warning(
            "Registration email delivery failed (%s)", type(error).__name__
        )


@router.post("/register/request", status_code=202)
def request_registration(
    request: RegistrationEmailRequest,
    background: BackgroundTasks,
    db: Db,
):
    if not settings.registration_enabled:
        raise HTTPException(status_code=404, detail="Registration unavailable")

    email = request.email.lower()
    result = {"status": "check_email"}
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        return result

    now = datetime.now(UTC)
    token = secrets.token_urlsafe(32)
    values = {
        "email": email,
        "organisation_name": request.organisation_name,
        "token_hash": hash_token(token),
        "created_at": now,
        "expires_at": now + timedelta(minutes=30),
    }
    statement = insert(PendingRegistration).values(**values)
    pending_id = db.scalar(
        statement.on_conflict_do_update(
            index_elements=[PendingRegistration.email],
            set_=values,
            where=PendingRegistration.expires_at <= now,
        ).returning(PendingRegistration.id)
    )
    db.commit()

    if pending_id is not None:
        background.add_task(deliver_activation, email, token)
    return result


class ActivateRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr = Field(min_length=43, max_length=43)
    password: SecretStr = Field(min_length=12, max_length=1024)


@router.post("/register/activate", response_model=UserResponse, status_code=201)
def activate_registration(request: ActivateRegistrationRequest, db: Db):
    if not settings.registration_enabled:
        raise HTTPException(status_code=404, detail="Registration unavailable")

    pending = db.scalar(
        select(PendingRegistration)
        .where(
            PendingRegistration.token_hash
            == hash_token(request.token.get_secret_value())
        )
        .with_for_update()
    )
    if pending is None or pending.expires_at <= datetime.now(UTC):
        raise HTTPException(
            status_code=400, detail="Invalid or expired activation link"
        )

    result = create_workspace_account(
        db,
        pending.organisation_name,
        pending.email,
        request.password.get_secret_value(),
    )
    db.delete(pending)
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
