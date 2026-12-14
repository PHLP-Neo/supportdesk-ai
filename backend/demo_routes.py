from fastapi import APIRouter, Cookie, HTTPException, Response
from sqlalchemy import func, select
from typing import Annotated, Literal
from datetime import UTC, datetime

from backend.auth import COOKIE_NAME, CurrentUser, Db, UserResponse, create_login_session, get_current_user
from backend.config import settings
from backend.demo_sandbox import cleanup_expired_sandboxes, provision_sandbox
from backend.models import Organisation, User

router = APIRouter(prefix="/api/v1/demo", tags=["visitor demo"])

MAX_RETAINED_SANDBOXES = 10
SANDBOX_PROVISION_LOCK = 384229001


@router.get("/status")
def demo_status() -> dict[str, bool]:
    return {"enabled": settings.visitor_demo_enabled}


@router.post("/start", response_model=UserResponse, status_code=201)
def start_demo(
    response: Response,
    db: Db,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
):
    if not settings.visitor_demo_enabled:
        raise HTTPException(status_code=404, detail="Visitor demo is disabled")

    db.execute(select(func.pg_advisory_xact_lock(SANDBOX_PROVISION_LOCK)))

    if token is not None:
        try:
            current = get_current_user(db, token)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
        else:
            organisation = db.get(Organisation, current.organisation_id)
            if organisation is not None and organisation.demo_expires_at is not None:
                response.status_code = 200
                return UserResponse.model_validate(current).model_copy(
                    update={"is_demo": True},
                )

    cleanup_expired_sandboxes(db, datetime.now(UTC))
    sandbox_count = db.scalar(
        select(func.count())
        .select_from(Organisation)
        .where(Organisation.demo_expires_at.is_not(None))
    )
    if sandbox_count >= MAX_RETAINED_SANDBOXES:
        raise HTTPException(status_code=503, detail="Visitor demo is at capacity")

    organisation, customer, _ = provision_sandbox(db)
    create_login_session(
        db,
        response,
        customer,
        token,
        deadline=organisation.demo_expires_at,
    )
    result = UserResponse.model_validate(customer).model_copy(
        update={"is_demo": True},
    )
    db.commit()
    return result


@router.post("/role/{role}", response_model=UserResponse)
def switch_demo_role(
    role: Literal["customer", "agent"],
    response: Response,
    user: CurrentUser,
    db: Db,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
):
    if not settings.visitor_demo_enabled:
        raise HTTPException(status_code=404, detail="Visitor demo is disabled")

    organisation = db.get(Organisation, user.organisation_id)
    if organisation is None or organisation.demo_expires_at is None:
        raise HTTPException(status_code=403, detail="Visitor sandbox required")

    target = db.execute(
        select(User).where(
            User.organisation_id == organisation.id,
            User.role == role,
        )
    ).scalar_one_or_none()

    if target is None:
        raise HTTPException(status_code=404, detail="Demo account unavailable")

    create_login_session(
        db,
        response,
        target,
        token,
        deadline=organisation.demo_expires_at,
    )
    result = UserResponse.model_validate(target).model_copy(
        update={"is_demo": True},
    )
    db.commit()
    return result
