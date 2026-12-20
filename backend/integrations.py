from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.auth import CurrentUser, Db
from backend.config import settings
from backend.models import Organisation, User

router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])

RESOLUTION_DESTINATION = "resolution-webhook"


class WebhookDestination(BaseModel):
    id: str
    label: str


class ResolutionWebhookSettings(BaseModel):
    destination: str | None
    approved_destinations: list[WebhookDestination]


class ResolutionWebhookUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination: str | None = Field(max_length=40)


def webhook_organisation(user: User, db: Session) -> Organisation:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")

    organisation = db.get(Organisation, user.organisation_id)
    if organisation is None or organisation.demo_expires_at is not None:
        raise HTTPException(
            status_code=403,
            detail="Webhook configuration requires a permanent organisation",
        )
    return organisation


def resolution_webhook_available() -> bool:
    secret = settings.resolution_webhook_secret
    return bool(
        settings.resolution_webhook_url is not None
        and secret
        and secret.get_secret_value()
    )


def approved_resolution_destinations() -> list[WebhookDestination]:
    if not resolution_webhook_available():
        return []

    return [
        WebhookDestination(
            id=RESOLUTION_DESTINATION,
            label="Ticket resolution receiver",
        ),
    ]


@router.get("/resolution-webhook", response_model=ResolutionWebhookSettings)
def get_resolution_webhook(user: CurrentUser, db: Db):
    organisation = webhook_organisation(user, db)
    return ResolutionWebhookSettings(
        destination=organisation.resolution_webhook_destination,
        approved_destinations=approved_resolution_destinations(),
    )


@router.put("/resolution-webhook", response_model=ResolutionWebhookSettings)
def update_resolution_webhook(
    payload: ResolutionWebhookUpdate, user: CurrentUser, db: Db
):
    organisation = webhook_organisation(user, db)
    approved = approved_resolution_destinations()
    if payload.destination is not None and payload.destination not in {
        destination.id for destination in approved
    }:
        raise HTTPException(
            status_code=422, detail="Webhook destination is not approved"
        )

    organisation.resolution_webhook_destination = payload.destination
    db.commit()
    return ResolutionWebhookSettings(
        destination=payload.destination,
        approved_destinations=approved,
    )
