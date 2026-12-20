from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from uuid import uuid4
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.models import Comment, Organisation, Ticket, TicketAuditEvent, User
from backend.security import hash_password

SAMPLE_TICKETS = (
    ("Cannot sign in", "The sign-in page loops after I enter my password."),
    ("Export stops halfway", "My report export stops at 50%."),
    ("Change notification email", "Where can I update my notification email?"),
    ("Invite a teammate", "I need to add a teammate to our workspace."),
    ("Dark mode request", "Could you add a dark mode option to the dashboard?"),
)


def provision_sandbox(db: Session) -> tuple[Organisation, User, User]:
    sandbox_id = uuid4().hex
    organisation = Organisation(
        name=f"Visitor sandbox {sandbox_id}",
        demo_expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
    )
    db.add(organisation)
    db.flush()

    customer = User(
        organisation_id=organisation.id,
        email=f"customer-{sandbox_id}@demo.invalid",
        password_hash=hash_password(token_urlsafe(32)),
        role="customer",
    )
    agent = User(
        organisation_id=organisation.id,
        email=f"agent-{sandbox_id}@demo.invalid",
        password_hash=hash_password(token_urlsafe(32)),
        role="agent",
    )
    db.add_all([customer, agent])
    db.flush()

    tickets = [
        Ticket(
            organisation_id=organisation.id,
            created_by_id=customer.id,
            title=title,
            description=description,
        )
        for title, description in SAMPLE_TICKETS
    ]
    db.add_all(tickets)
    db.flush()

    db.add_all(
        [
            Comment(
                organisation_id=organisation.id,
                ticket_id=tickets[0].id,
                author_id=agent.id,
                author_role=agent.role,
                body="Thanks for reporting this. Does it also happen in a private window?",
                is_internal=False,
            ),
            Comment(
                organisation_id=organisation.id,
                ticket_id=tickets[0].id,
                author_id=customer.id,
                author_role=customer.role,
                body="Yes, I tried a private window and got the same result.",
                is_internal=False,
            ),
        ]
    )
    db.flush()

    return organisation, customer, agent


def cleanup_expired_sandboxes(db: Session, now: datetime) -> int:
    expired_ids = list(
        db.scalars(
            select(Organisation.id)
            .where(Organisation.demo_expires_at <= now)
            .order_by(Organisation.id)
            .with_for_update()
        )
    )

    if not expired_ids:
        return 0

    for model in (TicketAuditEvent, Comment, Ticket, User):
        db.execute(delete(model).where(model.organisation_id.in_(expired_ids)))

    db.execute(delete(Organisation).where(Organisation.id.in_(expired_ids)))
    return len(expired_ids)
