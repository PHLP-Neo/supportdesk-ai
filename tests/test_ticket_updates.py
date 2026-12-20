import pytest
import httpx

from pydantic import SecretStr
from datetime import UTC, datetime, timedelta

from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from kombu.exceptions import OperationalError

from backend import job_dispatcher, job_tasks
from backend.models import BackgroundJob, Comment, Organisation, Ticket, TicketAuditEvent
from backend.job_worker import (
    claim_job,
    complete_job,
    recover_expired_leases,
)


ORIGIN = "http://127.0.0.1:8000"


def sign_in(client, account):
    response = client.post(
        "/api/v1/auth/login",
        headers={"Origin": ORIGIN},
        json={
            "email": account["email"],
            "password": account["password"],
        },
    )
    assert response.status_code == 200


@pytest.fixture
def editable_ticket(client, ticket_accounts):
    sign_in(client, ticket_accounts["owner"])

    response = client.post(
        "/api/v1/tickets",
        headers={"Origin": ORIGIN},
        json={
            "title": "Ticket update test",
            "description": "Check updates and audit history.",
        },
    )
    assert response.status_code == 201

    ticket = response.json()
    sign_in(client, ticket_accounts["agent"])

    return ticket


@pytest.mark.parametrize("staff_role", ["agent", "admin"])
def test_staff_update_records_changes_and_actor(
    client,
    ticket_accounts,
    editable_ticket,
    db_connection,
    staff_role,
):
    sign_in(client, ticket_accounts[staff_role])

    ticket_id = editable_ticket["id"]
    agent_id = ticket_accounts["agent"]["id"]

    response = client.patch(
        f"/api/v1/tickets/{ticket_id}",
        headers={"Origin": ORIGIN},
        json={
            "version": editable_ticket["version"],
            "priority": "high",
            "category": "bug",
            "status": "in_progress",
            "assigned_to_id": agent_id,
        },
    )

    assert response.status_code == 200
    updated = response.json()

    assert updated["version"] == editable_ticket["version"] + 1
    assert updated["priority"] == "high"
    assert updated["category"] == "bug"
    assert updated["status"] == "in_progress"
    assert updated["assigned_to_id"] == agent_id

    with Session(bind=db_connection) as session:
        stored = session.get(Ticket, ticket_id)
        assert stored.priority == "high"
        assert stored.version == updated["version"]

        audit = session.scalars(
            select(TicketAuditEvent).where(
                TicketAuditEvent.ticket_id == ticket_id,
            )
        ).one()

        assert audit.actor_id == ticket_accounts[staff_role]["id"]
        assert audit.organisation_id == editable_ticket["organisation_id"]
        assert audit.version_before == editable_ticket["version"]
        assert audit.version_after == updated["version"]
        assert audit.changes == {
            "priority": {"before": "normal", "after": "high"},
            "category": {"before": None, "after": "bug"},
            "status": {"before": "open", "after": "in_progress"},
            "assigned_to_id": {"before": None, "after": agent_id},
        }


def test_stale_update_does_not_overwrite_or_add_audit(
    client,
    editable_ticket,
    db_connection,
):
    ticket_id = editable_ticket["id"]
    url = f"/api/v1/tickets/{ticket_id}"

    first = client.patch(
        url,
        headers={"Origin": ORIGIN},
        json={"version": editable_ticket["version"], "priority": "high"},
    )
    assert first.status_code == 200

    second = client.patch(
        url,
        headers={"Origin": ORIGIN},
        json={"version": editable_ticket["version"], "priority": "urgent"},
    )
    assert second.status_code == 409

    with Session(bind=db_connection) as session:
        stored = session.get(Ticket, ticket_id)
        assert stored.priority == "high"
        assert stored.version == first.json()["version"]

        audits = session.scalars(
            select(TicketAuditEvent).where(
                TicketAuditEvent.ticket_id == ticket_id,
            )
        ).all()

        assert len(audits) == 1
        assert audits[0].changes == {
            "priority": {"before": "normal", "after": "high"},
        }


def test_failed_audit_insert_rolls_back_ticket_update(
    client,
    editable_ticket,
    db_connection,
):
    ticket_id = editable_ticket["id"]

    def invalidate_audit(_mapper, _connection, audit):
        audit.version_after = audit.version_before

    event.listen(TicketAuditEvent, "before_insert", invalidate_audit)

    try:
        with pytest.raises(IntegrityError):
            client.patch(
                f"/api/v1/tickets/{ticket_id}",
                headers={"Origin": ORIGIN},
                json={
                    "version": editable_ticket["version"],
                    "priority": "urgent",
                },
            )
    finally:
        event.remove(TicketAuditEvent, "before_insert", invalidate_audit)

    with Session(bind=db_connection) as session:
        stored = session.get(Ticket, ticket_id)

        assert stored.priority == editable_ticket["priority"]
        assert stored.version == editable_ticket["version"]

        audit_id = session.scalar(
            select(TicketAuditEvent.id).where(
                TicketAuditEvent.ticket_id == ticket_id,
            )
        )
        assert audit_id is None


def assert_ticket_unchanged(db_connection, original):
    with Session(bind=db_connection) as session:
        stored = session.get(Ticket, original["id"])

        for field in (
            "version",
            "priority",
            "category",
            "status",
            "assigned_to_id",
        ):
            assert getattr(stored, field) == original[field]

        audit_ids = session.scalars(
            select(TicketAuditEvent.id).where(
                TicketAuditEvent.ticket_id == original["id"],
            )
        ).all()

        assert audit_ids == []


@pytest.mark.parametrize(
    "actor,expected_status",
    [
        ("owner", 403),
        ("other_customer", 404),
        ("foreign_customer", 404),
        ("foreign_agent", 404),
        ("foreign_admin", 404),
    ],
)
def test_unauthorised_update_leaves_ticket_unchanged(
    client,
    ticket_accounts,
    editable_ticket,
    db_connection,
    actor,
    expected_status,
):
    sign_in(client, ticket_accounts[actor])

    response = client.patch(
        f"/api/v1/tickets/{editable_ticket['id']}",
        headers={"Origin": ORIGIN},
        json={
            "version": editable_ticket["version"],
            "priority": "urgent",
        },
    )

    assert response.status_code == expected_status
    assert_ticket_unchanged(db_connection, editable_ticket)


@pytest.mark.parametrize(
    "candidate",
    [
        "owner",
        "other_customer",
        "admin",
        "foreign_customer",
        "foreign_agent",
        "foreign_admin",
        "missing",
    ],
)
def test_ineligible_assignee_is_rejected_without_partial_update(
    client,
    ticket_accounts,
    editable_ticket,
    db_connection,
    candidate,
):
    assignee_id = (
        2147483647 if candidate == "missing" else ticket_accounts[candidate]["id"]
    )

    response = client.patch(
        f"/api/v1/tickets/{editable_ticket['id']}",
        headers={"Origin": ORIGIN},
        json={
            "version": editable_ticket["version"],
            "assigned_to_id": assignee_id,
            "priority": "urgent",
        },
    )

    assert response.status_code == 422
    assert_ticket_unchanged(db_connection, editable_ticket)


@pytest.fixture
def webhook_enabled_org(editable_ticket, db_connection, monkeypatch):
    monkeypatch.setattr(
        job_tasks.settings,
        "resolution_webhook_url",
        "https://receiver.example.test/hook",
    )
    monkeypatch.setattr(
        job_tasks.settings, "resolution_webhook_secret", SecretStr("local-test-only")
    )
    with Session(
        bind=db_connection, join_transaction_mode="create_savepoint"
    ) as db, db.begin():
        organisation = db.get(Organisation, editable_ticket["organisation_id"])
        organisation.resolution_webhook_destination = "resolution-webhook"


def test_status_lifecycle_records_each_transition(
    client, editable_ticket, db_connection, webhook_enabled_org,
):
    ticket_id = editable_ticket["id"]
    current = editable_ticket

    transitions = [
        ("open", "in_progress"),
        ("in_progress", "resolved"),
        ("resolved", "open"),
    ]

    for previous_status, next_status in transitions:
        assert current["status"] == previous_status

        response = client.patch(
            f"/api/v1/tickets/{ticket_id}",
            headers={"Origin": ORIGIN},
            json={
                "version": current["version"],
                "status": next_status,
            },
        )

        assert response.status_code == 200
        updated = response.json()
        assert updated["status"] == next_status
        assert updated["version"] == current["version"] + 1

        current = updated

    with Session(bind=db_connection) as session:
        stored = session.get(Ticket, ticket_id)
        assert stored.status == "open"
        assert stored.version == editable_ticket["version"] + 3

        audits = session.scalars(
            select(TicketAuditEvent)
            .where(TicketAuditEvent.ticket_id == ticket_id)
            .order_by(TicketAuditEvent.version_after)
        ).all()

        job = session.scalars(
            select(BackgroundJob).where(BackgroundJob.ticket_id == ticket_id)
        ).one()
        assert job.organisation_id == stored.organisation_id
        assert job.ticket_version == editable_ticket["version"] + 2
        assert job.kind == "ticket.resolved"
        assert job.payload == {
            "status": "resolved",
            "destination": "resolution-webhook",
        }
        assert job.state == "queued"
        assert job.attempts == 0

        assert len(audits) == 3

        for audit, (before, after) in zip(audits, transitions):
            assert audit.changes == {
                "status": {"before": before, "after": after},
            }


@pytest.mark.parametrize(
    "starting_status,target_status",
    [
        ("open", "resolved"),
        ("in_progress", "open"),
        ("resolved", "in_progress"),
    ],
)
def test_invalid_status_transition_changes_nothing(
    client,
    editable_ticket,
    db_connection,
    starting_status,
    target_status,
):
    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as session:
        ticket = session.get(Ticket, editable_ticket["id"])
        ticket.status = starting_status
        session.commit()

    original = {**editable_ticket, "status": starting_status}

    response = client.patch(
        f"/api/v1/tickets/{editable_ticket['id']}",
        headers={"Origin": ORIGIN},
        json={
            "version": editable_ticket["version"],
            "status": target_status,
            "priority": "urgent",
        },
    )

    assert response.status_code == 422
    assert_ticket_unchanged(db_connection, original)


def test_assignment_and_category_can_be_cleared(
    client,
    ticket_accounts,
    editable_ticket,
    db_connection,
):
    ticket_id = editable_ticket["id"]
    agent_id = ticket_accounts["agent"]["id"]
    url = f"/api/v1/tickets/{ticket_id}"

    assigned = client.patch(
        url,
        headers={"Origin": ORIGIN},
        json={
            "version": editable_ticket["version"],
            "assigned_to_id": agent_id,
            "category": "bug",
        },
    )
    assert assigned.status_code == 200

    cleared = client.patch(
        url,
        headers={"Origin": ORIGIN},
        json={
            "version": assigned.json()["version"],
            "assigned_to_id": None,
            "category": None,
        },
    )

    assert cleared.status_code == 200
    result = cleared.json()

    assert result["assigned_to_id"] is None
    assert result["category"] is None
    assert result["priority"] == editable_ticket["priority"]
    assert result["status"] == editable_ticket["status"]
    assert result["version"] == assigned.json()["version"] + 1

    with Session(bind=db_connection) as session:
        stored = session.get(Ticket, ticket_id)
        assert stored.assigned_to_id is None
        assert stored.category is None
        assert stored.version == result["version"]

        audits = session.scalars(
            select(TicketAuditEvent)
            .where(TicketAuditEvent.ticket_id == ticket_id)
            .order_by(TicketAuditEvent.version_after)
        ).all()

        assert len(audits) == 2
        assert audits[-1].changes == {
            "assigned_to_id": {"before": agent_id, "after": None},
            "category": {"before": "bug", "after": None},
        }


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"version": 1},
        {"version": 0, "priority": "high"},
        {"version": 1, "priority": None},
        {"version": 1, "status": None},
        {"version": 1, "priority": "critical"},
        {"version": 1, "status": "closed"},
        {"version": 1, "category": "billing"},
        {"version": 1, "assigned_to_id": 0},
        {"version": 1, "priority": "high", "organisation_id": 999},
        {"version": 1, "priority": "high", "created_by_id": 999},
        {"version": 1, "priority": "normal"},
    ],
)
def test_invalid_update_request_changes_nothing(
    client,
    editable_ticket,
    db_connection,
    payload,
):
    response = client.patch(
        f"/api/v1/tickets/{editable_ticket['id']}",
        headers={"Origin": ORIGIN},
        json=payload,
    )

    assert response.status_code == 422
    assert_ticket_unchanged(db_connection, editable_ticket)


def test_ticket_update_requires_login(
    client,
    editable_ticket,
    db_connection,
):
    client.cookies.clear()

    response = client.patch(
        f"/api/v1/tickets/{editable_ticket['id']}",
        headers={"Origin": ORIGIN},
        json={
            "version": editable_ticket["version"],
            "priority": "high",
        },
    )

    assert response.status_code == 401
    assert_ticket_unchanged(db_connection, editable_ticket)


@pytest.mark.parametrize(
    "origin",
    [None, "https://attacker.example", "null"],
)
def test_ticket_update_requires_trusted_origin(
    client,
    editable_ticket,
    db_connection,
    origin,
):
    headers = {} if origin is None else {"Origin": origin}

    response = client.patch(
        f"/api/v1/tickets/{editable_ticket['id']}",
        headers=headers,
        json={
            "version": editable_ticket["version"],
            "priority": "high",
        },
    )

    assert response.status_code == 403
    assert_ticket_unchanged(db_connection, editable_ticket)


def test_failed_job_insert_rolls_back_resolution(
    client, editable_ticket, db_connection, webhook_enabled_org
):
    ticket_id = editable_ticket["id"]
    url = f"/api/v1/tickets/{ticket_id}"
    headers = {"Origin": ORIGIN}

    started = client.patch(
        url,
        headers=headers,
        json={"version": editable_ticket["version"], "status": "in_progress"},
    )
    assert started.status_code == 200
    version = started.json()["version"]

    def invalidate_job(_mapper, _connection, job):
        job.attempts = -1

    event.listen(BackgroundJob, "before_insert", invalidate_job)
    try:
        with pytest.raises(IntegrityError, match="ck_background_job_attempts"):
            client.patch(
                url,
                headers=headers,
                json={"version": version, "status": "resolved"},
            )
    finally:
        event.remove(BackgroundJob, "before_insert", invalidate_job)

    with Session(bind=db_connection) as session:
        ticket = session.get(Ticket, ticket_id)
        assert ticket.status == "in_progress"
        assert ticket.version == version
        assert (
            session.scalar(
                select(TicketAuditEvent.id).where(
                    TicketAuditEvent.ticket_id == ticket_id,
                    TicketAuditEvent.version_after == version + 1,
                )
            )
            is None
        )
        assert (
            session.scalar(
                select(BackgroundJob.id).where(BackgroundJob.ticket_id == ticket_id)
            )
            is None
        )


def test_dispatch_retries_after_broker_failure(
    client, editable_ticket, db_connection, monkeypatch, webhook_enabled_org
):
    ticket = editable_ticket
    url = f"/api/v1/tickets/{ticket['id']}"
    for status in ("in_progress", "resolved"):
        response = client.patch(
            url,
            headers={"Origin": ORIGIN},
            json={"version": ticket["version"], "status": status},
        )
        assert response.status_code == 200
        ticket = response.json()

    published = []
    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:

        def publish(task, *, args, queue, retry):
            assert not db.in_transaction()
            published.append((task, args, queue, retry))
            if len(published) == 1:
                raise OperationalError("Redis unavailable")

        monkeypatch.setattr(job_dispatcher.celery_app, "send_task", publish)

        with pytest.raises(OperationalError, match="Redis unavailable"):
            job_dispatcher.dispatch_one(db)

        assert job_dispatcher.dispatch_one(db) is None

        with db.begin():
            job = db.scalars(
                select(BackgroundJob).where(BackgroundJob.ticket_id == ticket["id"])
            ).one()
            assert job.state == "queued"
            assert job.attempts == 0
            assert job.dispatch_after > job.created_at
            job_id = job.id
            job.dispatch_after = job.created_at

        assert job_dispatcher.dispatch_one(db) == job_id
        assert (
            published
            == [
                (
                    "supportdesk.deliver_ticket_resolved",
                    [job_id],
                    "supportdesk.webhooks",
                    False,
                ),
            ]
            * 2
        )


def test_resolution_job_can_only_be_claimed_once(editable_ticket, db_connection):
    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        with db.begin():
            ticket = db.get(Ticket, editable_ticket["id"])
            job = BackgroundJob(
                organisation_id=ticket.organisation_id,
                ticket_id=ticket.id,
                ticket_version=ticket.version,
                kind="ticket.resolved",
                payload={"status": "resolved"},
            )
            db.add(job)
            db.flush()
            job_id = job.id

        token = claim_job(db, job_id)
        assert token is not None
        assert claim_job(db, job_id) is None

        with db.begin():
            job = db.get(BackgroundJob, job_id)
            assert job.state == "running"
            assert job.attempts == 1
            assert job.lease_token == token
            assert job.lease_expires_at > job.created_at
            job.lease_expires_at = job.created_at

        assert complete_job(db, job_id, token) is False
        assert recover_expired_leases(db) == 1

        new_token = claim_job(db, job_id)
        assert new_token is not None
        assert new_token != token
        assert complete_job(db, job_id, token) is False
        assert complete_job(db, job_id, new_token) is True

        with db.begin():
            job = db.get(BackgroundJob, job_id)
            assert job.state == "succeeded"
            assert job.attempts == 2
            assert job.lease_token is None
            assert job.lease_expires_at is None


def test_classifier_only_dispatch_leaves_other_jobs_untouched(
    editable_ticket,
    ticket_accounts,
    db_connection,
    monkeypatch,
):
    monkeypatch.setattr(job_dispatcher.settings, "classifier_jobs_enabled", True)
    monkeypatch.setattr(job_dispatcher.settings, "draft_jobs_enabled", True)
    published = []

    def record_task(task, *, args, queue, retry):
        published.append((task, args, queue, retry))

    monkeypatch.setattr(job_dispatcher.celery_app, "send_task", record_task)

    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as db:
        with db.begin():
            ticket = db.get(Ticket, editable_ticket["id"])
            classifier, webhook, draft = [
                BackgroundJob(
                    organisation_id=ticket.organisation_id,
                    ticket_id=ticket.id,
                    ticket_version=ticket.version,
                    requested_by_id=ticket_accounts["agent"]["id"],
                    kind=kind,
                    state=state,
                    attempts=1 if state == "running" else 0,
                    lease_token="expired-worker" if state == "running" else None,
                    payload={},
                )
                for kind, state in (
                    ("ticket.classify", "running"),
                    ("ticket.resolved", "running"),
                    ("ticket.reply_draft", "queued"),
                )
            ]
            db.add_all([classifier, webhook, draft])
            db.flush()
            classifier.lease_expires_at = classifier.created_at
            webhook.lease_expires_at = webhook.created_at
            classifier_id, webhook_id, draft_id = (classifier.id, webhook.id, draft.id)

        assert job_dispatcher.dispatch_batch(db, kind="ticket.classify") == (1, 1)
        assert published == [
            (
                job_dispatcher.CLASSIFIER_TASK,
                [classifier_id],
                job_dispatcher.DRAFT_QUEUE,
                False,
            )
        ]

        with db.begin():
            classifier = db.get(BackgroundJob, classifier_id)
            webhook = db.get(BackgroundJob, webhook_id)
            draft = db.get(BackgroundJob, draft_id)
            assert classifier.state == "queued"
            assert classifier.lease_token is None
            assert webhook.state == "running"
            assert webhook.lease_token == "expired-worker"
            assert webhook.lease_expires_at is not None
            assert draft.state == "queued"
            assert draft.attempts == 0


def test_dispatch_batch_does_not_publish_exhausted_job(
    editable_ticket,
    db_connection,
    monkeypatch,
):
    def unexpected_publish(*args, **kwargs):
        pytest.fail("A job that exhausted its attempts was published")

    monkeypatch.setattr(
        job_dispatcher.celery_app,
        "send_task",
        unexpected_publish,
    )

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        with db.begin():
            ticket = db.get(Ticket, editable_ticket["id"])
            job = BackgroundJob(
                organisation_id=ticket.organisation_id,
                ticket_id=ticket.id,
                ticket_version=ticket.version,
                kind="ticket.resolved",
                payload={"status": "resolved"},
                state="running",
                attempts=3,
                lease_token="expired-worker",
            )
            db.add(job)
            db.flush()
            job.lease_expires_at = job.created_at
            job_id = job.id

        assert job_dispatcher.dispatch_batch(db) == (1, 0)

        with db.begin():
            job = db.get(BackgroundJob, job_id)
            assert job.state == "failed"
            assert job.attempts == 3
            assert job.error_code == "lease_expired"
            assert job.lease_token is None
            assert job.lease_expires_at is None


def test_webhook_queued_before_disable_is_not_sent(
    client,
    editable_ticket,
    ticket_accounts,
    db_connection,
    monkeypatch,
    webhook_enabled_org,
):
    ticket = editable_ticket
    url = f"/api/v1/tickets/{ticket['id']}"
    headers = {"Origin": ORIGIN}

    for status in ("in_progress", "resolved"):
        response = client.patch(
            url, headers=headers, json={"version": ticket["version"], "status": status}
        )
        assert response.status_code == 200
        ticket = response.json()

    with Session(bind=db_connection) as db:
        job_id = db.scalars(
            select(BackgroundJob.id).where(BackgroundJob.ticket_id == ticket["id"])
        ).one()

    sign_in(client, ticket_accounts["admin"])
    disabled = client.put(
        "/api/v1/integrations/resolution-webhook",
        headers=headers,
        json={"destination": None},
    )
    assert disabled.status_code == 200

    def unexpected_post(*args, **kwargs):
        pytest.fail("A disabled webhook attempted an HTTP request")

    monkeypatch.setattr(job_tasks.httpx, "post", unexpected_post)
    monkeypatch.setattr(
        job_tasks,
        "Session",
        lambda _engine: Session(
            bind=db_connection, join_transaction_mode="create_savepoint"
        ),
    )
    job_tasks.deliver_ticket_resolved.run(job_id)

    with Session(bind=db_connection) as db:
        job = db.get(BackgroundJob, job_id)
        assert job.state == "failed"
        assert job.error_code == "webhook_destination_disabled"
        assert job.lease_token is None


@pytest.mark.parametrize(
    "outcome,previous_attempts,state,error_code,delay",
    [
        ("timeout", 0, "queued", "webhook_timeout", (10, 12)),
        (503, 0, "queued", "webhook_http_503", (10, 12)),
        (503, 1, "queued", "webhook_http_503", (20, 22)),
        (503, 2, "failed", "webhook_http_503", None),
        (400, 0, "failed", "webhook_http_400", None),
    ],
)
def test_webhook_failure_policy(
    editable_ticket,
    db_connection,
    monkeypatch,
    outcome,
    previous_attempts,
    state,
    error_code,
    delay,
    webhook_enabled_org,
):
    def make_session():
        return Session(
            bind=db_connection,
            join_transaction_mode="create_savepoint",
        )

    def deliver(url, **kwargs):
        if outcome == "timeout":
            raise httpx.ReadTimeout("test timeout")
        return httpx.Response(outcome, request=httpx.Request("POST", url))

    def unexpected_publish(*args, **kwargs):
        pytest.fail("An unavailable or failed job was published")

    monkeypatch.setattr(job_tasks, "Session", lambda _engine: make_session())
    monkeypatch.setattr(
        job_tasks.settings, "resolution_webhook_url", "http://127.0.0.1:8090/"
    )
    monkeypatch.setattr(
        job_tasks.settings, "resolution_webhook_secret", SecretStr("test-only")
    )
    monkeypatch.setattr(job_tasks.httpx, "post", deliver)
    monkeypatch.setattr(job_dispatcher.celery_app, "send_task", unexpected_publish)

    with make_session() as db, db.begin():
        ticket = db.get(Ticket, editable_ticket["id"])
        job = BackgroundJob(
            organisation_id=ticket.organisation_id,
            ticket_id=ticket.id,
            ticket_version=ticket.version,
            kind="ticket.resolved",
            payload={"status": "resolved", "destination": "resolution-webhook"},
            attempts=previous_attempts,
        )
        db.add(job)
        db.flush()
        job_id = job.id

    job_tasks.deliver_ticket_resolved.run(job_id)

    with make_session() as db:
        with db.begin():
            job = db.get(BackgroundJob, job_id)
            assert job.state == state
            assert job.error_code == error_code
            assert job.attempts == previous_attempts + 1
            assert job.lease_token is None
            assert job.lease_expires_at is None

            if delay is not None:
                now = db.scalar(select(func.now()))
                seconds = (job.available_at - now).total_seconds()
                assert delay[0] <= seconds <= delay[1]
                assert job.dispatch_after == job.available_at
                job.dispatch_after = now

        assert job_dispatcher.dispatch_one(db) is None
        assert claim_job(db, job_id) is None


def test_job_status_is_visible_only_to_staff_in_the_same_organisation(
    client,
    editable_ticket,
    ticket_accounts,
    db_connection,
    webhook_enabled_org,
):
    ticket = editable_ticket
    ticket_url = f"/api/v1/tickets/{ticket['id']}"
    for status in ("in_progress", "resolved"):
        updated = client.patch(
            ticket_url,
            headers={"Origin": ORIGIN},
            json={"version": ticket["version"], "status": status},
        )
        assert updated.status_code == 200
        ticket = updated.json()

    with Session(bind=db_connection) as db:
        job_id = db.scalars(
            select(BackgroundJob.id).where(BackgroundJob.ticket_id == ticket["id"])
        ).one()

    job_url = f"/api/v1/jobs/{job_id}"
    for role in ("agent", "admin"):
        sign_in(client, ticket_accounts[role])
        response = client.get(job_url)
        assert response.status_code == 200
        job = response.json()
        assert job["id"] == job_id
        assert job["ticket_id"] == ticket["id"]
        assert job["kind"] == "ticket.resolved"
        assert job["state"] == "queued"
        assert job["attempts"] == 0
        assert job["error_code"] is None
        assert "lease_token" not in job

    sign_in(client, ticket_accounts["owner"])
    assert client.get(job_url).status_code == 403

    sign_in(client, ticket_accounts["foreign_agent"])
    assert client.get(job_url).status_code == 404

    client.cookies.clear()
    assert client.get(job_url).status_code == 401


def test_operations_summary_counts_only_current_unresolved_tickets_in_organisation(
    client,
    ticket_accounts,
    db_connection,
):
    rows = [
        ("owner", "open", "high"),
        ("owner", "in_progress", "high"),
        ("owner", "open", "low"),
        ("owner", "resolved", "urgent"),
        ("foreign_customer", "open", "normal"),
    ]
    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db, db.begin():
        for account, status, priority in rows:
            owner = ticket_accounts[account]
            db.add(
                Ticket(
                    organisation_id=owner["organisation_id"],
                    created_by_id=owner["id"],
                    title=f"Operations fixture: {status} {priority}",
                    description="Verify dashboard ticket totals.",
                    status=status,
                    priority=priority,
                )
            )

    url = "/api/v1/operations/summary"
    for account in ("owner", "agent"):
        sign_in(client, ticket_accounts[account])
        assert client.get(url).status_code == 403

    sign_in(client, ticket_accounts["admin"])
    response = client.get(url)
    assert response.status_code == 200
    assert response.json() == {
        "open_by_status": {"open": 2, "in_progress": 1},
        "open_by_priority": {"low": 1, "normal": 0, "high": 2, "urgent": 0},
    }

    sign_in(client, ticket_accounts["foreign_admin"])
    response = client.get(url)
    assert response.status_code == 200
    assert response.json() == {
        "open_by_status": {"open": 1, "in_progress": 0},
        "open_by_priority": {"low": 0, "normal": 1, "high": 0, "urgent": 0},
    }


def test_operations_durations_use_utc_cohort_and_first_public_agent_events(
    client,
    ticket_accounts,
    db_connection,
):
    day = datetime(2026, 12, 19, tzinfo=UTC)
    owner = ticket_accounts["owner"]
    agent = ticket_accounts["agent"]
    foreign = ticket_accounts["foreign_customer"]

    def ticket(account, created_at, status="open"):
        return Ticket(
            organisation_id=account["organisation_id"],
            created_by_id=account["id"],
            title="Operations duration fixture",
            description="Verify first reply and resolution times.",
            created_at=created_at,
            status=status,
        )

    reopened = ticket(owner, day)
    resolved = ticket(owner, day + timedelta(hours=23), status="resolved")
    unfinished = ticket(owner, day + timedelta(hours=23, minutes=59))

    with Session(
        bind=db_connection, join_transaction_mode="create_savepoint"
    ) as db, db.begin():
        db.add_all(
            [
                reopened,
                resolved,
                unfinished,
                ticket(owner, day + timedelta(days=1)),
                ticket(foreign, day),
            ]
        )
        db.flush()

        for target, author, internal, minutes in (
            (reopened, owner, False, 2),
            (reopened, agent, True, 5),
            (reopened, agent, False, 10),
            (reopened, agent, False, 20),
            (resolved, agent, False, 30),
        ):
            db.add(
                Comment(
                    organisation_id=target.organisation_id,
                    ticket_id=target.id,
                    author_id=author["id"],
                    body="Operations fixture comment.",
                    is_internal=internal,
                    created_at=target.created_at + timedelta(minutes=minutes),
                )
            )

        for target, version, before, after, minutes in (
            (reopened, 1, "in_progress", "resolved", 60),
            (reopened, 2, "resolved", "open", 90),
            (resolved, 1, "in_progress", "resolved", 120),
        ):
            db.add(
                TicketAuditEvent(
                    organisation_id=target.organisation_id,
                    ticket_id=target.id,
                    actor_id=agent["id"],
                    version_before=version,
                    version_after=version + 1,
                    changes={"status": {"before": before, "after": after}},
                    created_at=target.created_at + timedelta(minutes=minutes),
                )
            )

    sign_in(client, ticket_accounts["admin"])
    url = "/api/v1/operations/durations"
    response = client.get(
        url,
        params={
            "start_date": "2026-12-19",
            "end_date": "2026-12-19",
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "start_date": "2026-12-19",
        "end_date": "2026-12-19",
        "ticket_count": 3,
        "first_reply_median_seconds": 1200.0,
        "without_first_reply": 1,
        "resolution_median_seconds": 5400.0,
        "without_resolution": 1,
    }

    assert (
        client.get(
            url,
            params={
                "start_date": "2026-12-20",
                "end_date": "2026-12-19",
            },
        ).status_code
        == 422
    )


def test_admin_lists_only_own_jobs_with_state_filter_and_pagination(
    client,
    editable_ticket,
    ticket_accounts,
    db_connection,
):
    sign_in(client, ticket_accounts["foreign_customer"])
    response = client.post(
        "/api/v1/tickets",
        headers={"Origin": ORIGIN},
        json={"title": "Foreign job ticket", "description": "Job list scope check"},
    )
    assert response.status_code == 201
    foreign_ticket_id = response.json()["id"]

    with Session(
        bind=db_connection, join_transaction_mode="create_savepoint"
    ) as db, db.begin():
        own_ticket = db.get(Ticket, editable_ticket["id"])
        foreign_ticket = db.get(Ticket, foreign_ticket_id)
        jobs = [
            BackgroundJob(
                organisation_id=ticket.organisation_id,
                ticket_id=ticket.id,
                ticket_version=ticket.version,
                kind=kind,
                state=state,
                payload={},
            )
            for ticket, kind, state in (
                (own_ticket, "ticket.resolved", "failed"),
                (own_ticket, "ticket.classify", "queued"),
                (foreign_ticket, "ticket.resolved", "failed"),
            )
        ]
        db.add_all(jobs)
        db.flush()
        failed_id, queued_id, foreign_id = [job.id for job in jobs]

    url = "/api/v1/jobs"
    for account in ("owner", "agent"):
        sign_in(client, ticket_accounts[account])
        assert client.get(url).status_code == 403

    sign_in(client, ticket_accounts["admin"])
    response = client.get(url)
    assert response.status_code == 200
    assert [job["id"] for job in response.json()] == [queued_id, failed_id]
    assert all("payload" not in job and "result" not in job for job in response.json())

    response = client.get(url, params={"state": "failed"})
    assert response.status_code == 200
    assert [job["id"] for job in response.json()] == [failed_id]

    response = client.get(url, params={"limit": 1, "offset": 1})
    assert response.status_code == 200
    assert [job["id"] for job in response.json()] == [failed_id]

    sign_in(client, ticket_accounts["foreign_admin"])
    response = client.get(url)
    assert response.status_code == 200
    assert [job["id"] for job in response.json()] == [foreign_id]


def test_admin_can_retry_failed_job_without_creating_a_new_job(
    client,
    editable_ticket,
    ticket_accounts,
    db_connection,
):
    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db, db.begin():
        ticket = db.get(Ticket, editable_ticket["id"])
        job = BackgroundJob(
            organisation_id=ticket.organisation_id,
            ticket_id=ticket.id,
            ticket_version=ticket.version,
            kind="ticket.resolved",
            payload={"status": "resolved"},
            state="failed",
            attempts=3,
            error_code="webhook_http_503",
        )
        db.add(job)
        db.flush()
        job_id = job.id

    url = f"/api/v1/jobs/{job_id}/retry"
    headers = {"Origin": ORIGIN}

    sign_in(client, ticket_accounts["agent"])
    assert client.post(url, headers=headers).status_code == 403

    sign_in(client, ticket_accounts["foreign_admin"])
    assert client.post(url, headers=headers).status_code == 404

    sign_in(client, ticket_accounts["admin"])
    response = client.post(url, headers=headers)
    assert response.status_code == 202
    assert response.json()["id"] == job_id
    assert response.json()["state"] == "queued"
    assert response.json()["attempts"] == 0
    assert response.json()["manual_retries"] == 1
    assert response.json()["error_code"] is None

    assert client.post(url, headers=headers).status_code == 409

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        assert claim_job(db, job_id) is not None
        with db.begin():
            job = db.get(BackgroundJob, job_id)
            assert job.state == "running"
            assert job.attempts == 1
            assert job.manual_retries == 1
            assert job.payload == {"status": "resolved"}


@pytest.mark.parametrize(
    "initial,selected,outcome",
    [
        (None, "bug", "accepted"),
        (None, "question", "overridden"),
        ("bug", "bug", "accepted"),
    ],
)
def test_ticket_update_records_classifier_feedback(
    client,
    editable_ticket,
    ticket_accounts,
    db_connection,
    initial,
    selected,
    outcome,
):
    ticket_id = editable_ticket["id"]
    version = editable_ticket["version"]

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db, db.begin():
        ticket = db.get(Ticket, ticket_id)
        ticket.category = initial
        job = BackgroundJob(
            organisation_id=ticket.organisation_id,
            ticket_id=ticket_id,
            ticket_version=version,
            kind="ticket.classify",
            requested_by_id=ticket_accounts["agent"]["id"],
            payload={},
            state="succeeded",
            attempts=1,
            result={"category": "bug", "model_version": "test-v1"},
        )
        db.add(job)
        db.flush()
        job_id = job.id

    url = f"/api/v1/tickets/{ticket_id}"
    headers = {"Origin": ORIGIN}
    update = {
        "version": version,
        "category": selected,
        "classification_job_id": job_id,
    }
    response = client.patch(url, headers=headers, json=update)
    assert response.status_code == 200
    assert response.json()["category"] == selected
    assert response.json()["version"] == version + 1

    stale = client.patch(
        url,
        headers=headers,
        json={**update, "version": version + 1},
    )
    assert stale.status_code == 409

    with Session(bind=db_connection) as db:
        audit = db.scalars(
            select(TicketAuditEvent).where(TicketAuditEvent.ticket_id == ticket_id)
        ).one()
        assert audit.classification_feedback == {
            "job_id": job_id,
            "model_version": "test-v1",
            "suggested_category": "bug",
            "selected_category": selected,
            "outcome": outcome,
        }
        if initial == selected:
            assert audit.changes == {}

    sign_in(client, ticket_accounts["owner"])
    history = client.get(f"{url}/history")
    assert history.status_code == 200
    (entry,) = history.json()
    assert "classification_feedback" not in entry


def test_operations_queue_reports_only_the_current_organisation(
    client, editable_ticket, ticket_accounts, db_connection
):
    foreign_owner = ticket_accounts["foreign_customer"]

    with Session(
        bind=db_connection, join_transaction_mode="create_savepoint"
    ) as db, db.begin():
        own_ticket = db.get(Ticket, editable_ticket["id"])
        foreign_ticket = Ticket(
            organisation_id=foreign_owner["organisation_id"],
            created_by_id=foreign_owner["id"],
            title="Foreign queue fixture",
            description="Check operations queue isolation.",
        )
        db.add(foreign_ticket)
        db.flush()
        now = db.scalar(select(func.now()))

        for ticket, state, age in (
            (own_ticket, "queued", 30),
            (own_ticket, "queued", 10),
            (own_ticket, "failed", 60),
            (own_ticket, "running", 90),
            (foreign_ticket, "queued", 120),
        ):
            db.add(BackgroundJob(
                organisation_id=ticket.organisation_id,
                ticket_id=ticket.id,
                ticket_version=ticket.version,
                kind="ticket.classify",
                state=state,
                payload={},
                created_at=now - timedelta(minutes=age),
            ))

    url = "/api/v1/operations/queue"
    sign_in(client, ticket_accounts["agent"])
    assert client.get(url).status_code == 403

    sign_in(client, ticket_accounts["admin"])
    response = client.get(url)
    assert response.status_code == 200
    assert response.json() == {
        "queued": 2,
        "failed": 1,
        "oldest_queued_age_seconds": 1800.0,
    }

    sign_in(client, ticket_accounts["foreign_admin"])
    response = client.get(url)
    assert response.status_code == 200
    assert response.json() == {
        "queued": 1,
        "failed": 0,
        "oldest_queued_age_seconds": 7200.0,
    }
