from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

import backend.tickets as ticket_routes
from backend.config import settings
from backend.database import engine, get_db
from backend.main import app
from backend.models import (
    LoginSession,
    Organisation,
    Ticket,
    TicketAuditEvent,
    User,
)
from backend.security import hash_password

ORIGIN = "http://127.0.0.1:8000"


def test_overlapping_updates_allow_only_one_winner(monkeypatch):
    if engine.url.database != "supportdesk_test":
        raise RuntimeError("Run tests with POSTGRES_DB=supportdesk_test")

    monkeypatch.setattr(settings, "allowed_origins", [ORIGIN])
    monkeypatch.setattr(settings, "session_cookie_secure", False)

    email = f"race-{uuid4().hex}@example.com"
    password = "concurrency-test-password-123"

    with Session(engine) as session:
        organisation = Organisation(name="Concurrency test organisation")
        session.add(organisation)
        session.flush()

        agent = User(
            organisation_id=organisation.id,
            email=email,
            password_hash=hash_password(password),
            role="agent",
        )
        session.add(agent)
        session.flush()

        ticket = Ticket(
            organisation_id=organisation.id,
            created_by_id=agent.id,
            title="Concurrent update test",
            description="Two requests use the same version.",
        )
        session.add(ticket)
        session.flush()

        organisation_id = organisation.id
        agent_id = agent.id
        race_ticket_id = ticket.id
        initial_version = ticket.version

        session.commit()

    try:

        def independent_db():
            with Session(engine) as session:
                session.execute(text("SET LOCAL statement_timeout = '10s'"))
                yield session

        monkeypatch.setitem(
            app.dependency_overrides,
            get_db,
            independent_db,
        )

        barrier = Barrier(2, timeout=15)
        original_lookup = ticket_routes.get_visible_ticket

        def synchronised_lookup(ticket_id, user, db):
            loaded_ticket = original_lookup(ticket_id, user, db)

            if ticket_id == race_ticket_id:
                barrier.wait()

            return loaded_ticket

        monkeypatch.setattr(
            ticket_routes,
            "get_visible_ticket",
            synchronised_lookup,
        )

        with (
            TestClient(app, base_url=ORIGIN) as first_client,
            TestClient(app, base_url=ORIGIN) as second_client,
        ):
            for client in (first_client, second_client):
                login = client.post(
                    "/api/v1/auth/login",
                    headers={"Origin": ORIGIN},
                    json={"email": email, "password": password},
                )
                assert login.status_code == 200

            def send_update(client, priority):
                return client.patch(
                    f"/api/v1/tickets/{race_ticket_id}",
                    headers={"Origin": ORIGIN},
                    json={
                        "version": initial_version,
                        "priority": priority,
                    },
                )

            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [
                    executor.submit(send_update, first_client, "high"),
                    executor.submit(send_update, second_client, "urgent"),
                ]
                responses = [future.result(timeout=30) for future in futures]

        assert sorted(response.status_code for response in responses) == [200, 409]

        winner = next(
            response.json() for response in responses if response.status_code == 200
        )

        assert winner["version"] == initial_version + 1

        with Session(engine) as session:
            stored = session.get(Ticket, race_ticket_id)

            assert stored.version == initial_version + 1
            assert stored.priority == winner["priority"]

            audit = session.scalars(
                select(TicketAuditEvent).where(
                    TicketAuditEvent.ticket_id == race_ticket_id,
                )
            ).one()

            assert audit.actor_id == agent_id
            assert audit.version_before == initial_version
            assert audit.version_after == initial_version + 1
            assert audit.changes == {
                "priority": {
                    "before": "normal",
                    "after": winner["priority"],
                },
            }

    finally:
        with Session(engine) as session:
            session.execute(
                delete(TicketAuditEvent).where(
                    TicketAuditEvent.ticket_id == race_ticket_id,
                )
            )
            session.execute(delete(Ticket).where(Ticket.id == race_ticket_id))
            session.execute(
                delete(LoginSession).where(
                    LoginSession.user_id == agent_id,
                )
            )
            session.execute(delete(User).where(User.id == agent_id))
            session.execute(
                delete(Organisation).where(
                    Organisation.id == organisation_id,
                )
            )
            session.commit()


def test_overlapping_invitation_acceptance_creates_one_account(monkeypatch):
    import secrets
    from datetime import UTC, datetime, timedelta

    from backend.auth import hash_token
    from backend.models import OrganisationInvitation

    assert engine.url.database == "supportdesk_test"
    monkeypatch.setattr(settings, "allowed_origins", [ORIGIN])

    token = secrets.token_urlsafe(32)
    suffix = uuid4().hex
    email = f"invitee-{suffix}@example.com"

    with Session(engine) as db, db.begin():
        organisation = Organisation(name=f"Invitation race {suffix}")
        db.add(organisation)
        db.flush()
        organisation_id = organisation.id

        admin = User(
            organisation_id=organisation_id,
            email=f"inviter-{suffix}@example.com",
            password_hash=hash_password("inviter-test-password"),
            role="admin",
        )
        db.add(admin)
        db.flush()
        db.add(
            OrganisationInvitation(
                organisation_id=organisation_id,
                created_by_id=admin.id,
                email=email,
                role="customer",
                token_hash=hash_token(token),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )

    barrier = Barrier(2, timeout=15)

    def independent_db():
        with Session(engine) as db:
            db.execute(text("SET LOCAL statement_timeout = '10s'"))
            barrier.wait()
            yield db

    def redeem():
        with TestClient(app, base_url=ORIGIN) as client:
            return client.post(
                "/api/v1/auth/invitations/accept",
                headers={"Origin": ORIGIN},
                json={"token": token, "password": "concurrent-invite-password"},
            ).status_code

    monkeypatch.setitem(app.dependency_overrides, get_db, independent_db)
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(redeem)
            second = executor.submit(redeem)
            assert sorted([first.result(timeout=30), second.result(timeout=30)]) == [
                201,
                400,
            ]

        with Session(engine) as db:
            user = db.scalars(select(User).where(User.email == email)).one()
            assert user.organisation_id == organisation_id
            assert user.role == "customer"
    finally:
        with Session(engine) as db, db.begin():
            db.execute(
                delete(OrganisationInvitation).where(
                    OrganisationInvitation.organisation_id == organisation_id,
                )
            )
            db.execute(delete(User).where(User.organisation_id == organisation_id))
            db.execute(delete(Organisation).where(Organisation.id == organisation_id))
