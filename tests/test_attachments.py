import hashlib

import pytest

from botocore.exceptions import ClientError
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from types import SimpleNamespace
from unittest.mock import MagicMock
from backend.models import Attachment, Organisation, Ticket, User
from io import BytesIO

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from starlette.datastructures import Headers

from backend.attachments import upload_attachment
from backend.database import engine
from datetime import UTC, datetime, timedelta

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
def storage_client(monkeypatch):
    storage = MagicMock()

    monkeypatch.setattr(
        "backend.attachments.StorageSettings",
        lambda: SimpleNamespace(
            storage_bucket="test-attachments",
        ),
    )

    monkeypatch.setattr(
        "backend.attachments.create_storage_client",
        lambda settings: storage,
    )

    return storage


@pytest.fixture
def attachment_url(client, ticket_accounts):
    sign_in(client, ticket_accounts["owner"])

    response = client.post(
        "/api/v1/tickets",
        headers={"Origin": ORIGIN},
        json={
            "title": "Attachment test",
            "description": "Testing file uploads.",
        },
    )

    assert response.status_code == 201

    return f"/api/v1/tickets/{response.json()['id']}/attachments"


def upload_file(
    client,
    url,
    filename="example.txt",
    content=b"Hello World",
    content_type="text/plain",
):
    return client.post(
        url,
        headers={"Origin": ORIGIN},
        files={
            "file": (filename, content, content_type),
        },
    )


@pytest.mark.parametrize(
    "role",
    ["owner", "agent", "admin"],
)
def test_authorised_upload(
    client,
    ticket_accounts,
    attachment_url,
    storage_client,
    db_connection,
    role,
):
    sign_in(client, ticket_accounts[role])

    response = upload_file(client, attachment_url)

    assert response.status_code == 201

    data = response.json()

    assert data["original_filename"] == "example.txt"
    assert data["uploaded_by_id"] == ticket_accounts[role]["id"]
    assert data["size_bytes"] == 11
    assert data["content_type"] == "text/plain"
    assert data["sha256"] == hashlib.sha256(b"Hello World").hexdigest()
    assert "object_key" not in data

    storage_client.put_object.assert_called_once()

    stored_key = db_connection.scalar(
        select(Attachment.object_key).where(
            Attachment.id == data["id"],
        )
    )

    assert stored_key is not None

    storage_client.put_object.assert_called_once_with(
        Bucket="test-attachments",
        Key=stored_key,
        Body=b"Hello World",
        ContentType="text/plain",
    )


@pytest.mark.parametrize(
    "role",
    [
        "other_customer",
        "foreign_customer",
        "foreign_agent",
        "foreign_admin",
    ],
)
def test_unauthorised_upload(
    client,
    ticket_accounts,
    attachment_url,
    storage_client,
    role,
):
    sign_in(client, ticket_accounts[role])

    response = upload_file(client, attachment_url)

    assert response.status_code == 404

    storage_client.put_object.assert_not_called()


@pytest.mark.parametrize(
    "filename, content, content_type",
    [
        ("empty.txt", b"", "text/plain"),
        ("fake.png", b"Not a PNG", "image/png"),
        ("example.pdf", b"example", "application/pdf"),
        ("large.txt", b"a" * (5 * 1024 * 1024 + 1), "text/plain"),
    ],
)
def test_invalid_upload(
    client,
    attachment_url,
    storage_client,
    filename,
    content,
    content_type,
):
    response = upload_file(
        client,
        attachment_url,
        filename,
        content,
        content_type,
    )

    assert response.status_code == 422

    storage_client.put_object.assert_not_called()


def test_duplicate_attachment_rejected(
    client,
    attachment_url,
    storage_client,
):
    first = upload_file(client, attachment_url)

    assert first.status_code == 201

    second = upload_file(
        client,
        attachment_url,
        filename="renamed.txt",
    )

    assert second.status_code == 409
    assert second.json()["detail"] == "Duplicate attachment"

    storage_client.put_object.assert_called_once()


def test_attachment_limit(
    client,
    attachment_url,
    storage_client,
):
    for index in range(3):
        response = upload_file(
            client,
            attachment_url,
            filename=f"file{index}.txt",
            content=f"Content {index}".encode(),
        )

        assert response.status_code == 201

    response = upload_file(
        client,
        attachment_url,
        filename="fourth.txt",
        content=b"Fourth attachment",
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Attachment limit reached"

    assert storage_client.put_object.call_count == 3


def test_storage_failure_rolls_back_attachment(
    client,
    attachment_url,
    storage_client,
    db_connection,
):
    storage_client.put_object.side_effect = ClientError(
        {
            "Error": {
                "Code": "InternalError",
                "Message": "Simulated storage failure",
            }
        },
        "PutObject",
    )

    response = upload_file(client, attachment_url)

    assert response.status_code == 503
    assert response.json()["detail"] == "Attachment storage unavailable"

    ticket_id = int(attachment_url.split("/")[-2])

    stored_attachment = db_connection.scalar(
        select(Attachment.id).where(
            Attachment.ticket_id == ticket_id,
        )
    )

    assert stored_attachment is None

    storage_client.put_object.assert_called_once()


def test_commit_failure_removes_uploaded_object(
    client,
    attachment_url,
    storage_client,
    db_connection,
    monkeypatch,
):
    def fail_commit(self):
        raise IntegrityError(
            "INSERT",
            {},
            Exception("Simulated constraint violation"),
        )

    monkeypatch.setattr(Session, "commit", fail_commit)

    response = upload_file(client, attachment_url)

    assert response.status_code == 500

    storage_client.put_object.assert_called_once()

    uploaded_key = storage_client.put_object.call_args.kwargs["Key"]

    storage_client.delete_object.assert_called_once_with(
        Bucket="test-attachments",
        Key=uploaded_key,
    )

    stored = db_connection.scalar(
        select(Attachment.id).where(
            Attachment.object_key == uploaded_key,
        )
    )

    assert stored is None


def test_cleanup_failure_is_logged(
    client,
    attachment_url,
    storage_client,
    monkeypatch,
    caplog,
):
    def fail_commit(self):
        raise IntegrityError(
            "INSERT",
            {},
            Exception("Simulated constraint violation"),
        )

    monkeypatch.setattr(Session, "commit", fail_commit)

    storage_client.delete_object.side_effect = ClientError(
        {
            "Error": {
                "Code": "InternalError",
                "Message": "Cleanup failed",
            }
        },
        "DeleteObject",
    )

    response = upload_file(client, attachment_url)

    assert response.status_code == 500

    storage_client.put_object.assert_called_once()
    storage_client.delete_object.assert_called_once()

    uploaded_key = storage_client.put_object.call_args.kwargs["Key"]

    assert "Failed to clean up orphaned attachment" in caplog.text
    assert uploaded_key in caplog.text


def test_uncertain_commit_preserves_object(
    client,
    attachment_url,
    storage_client,
    monkeypatch,
    caplog,
):
    def fail_commit(self):
        raise OperationalError(
            "COMMIT",
            {},
            Exception("Database connection lost"),
        )

    monkeypatch.setattr(Session, "commit", fail_commit)

    response = upload_file(client, attachment_url)

    assert response.status_code == 503

    storage_client.put_object.assert_called_once()
    storage_client.delete_object.assert_not_called()

    assert "requires reconciliation" in caplog.text


def test_lost_commit_confirmation_preserves_data(
    client,
    attachment_url,
    storage_client,
    db_connection,
    monkeypatch,
):
    original_commit = Session.commit

    def commit_then_disconnect(self):
        original_commit(self)

        raise OperationalError(
            "COMMIT",
            {},
            Exception("Confirmation lost"),
        )

    monkeypatch.setattr(
        Session,
        "commit",
        commit_then_disconnect,
    )

    response = upload_file(client, attachment_url)

    assert response.status_code == 503

    storage_client.put_object.assert_called_once()
    storage_client.delete_object.assert_not_called()

    uploaded_key = storage_client.put_object.call_args.kwargs["Key"]

    stored = db_connection.scalar(
        select(Attachment.id).where(
            Attachment.object_key == uploaded_key,
        )
    )

    assert stored is not None


@pytest.fixture
def uploaded_attachment(
    client,
    attachment_url,
    storage_client,
):
    response = upload_file(client, attachment_url)

    assert response.status_code == 201

    return response.json()


def test_empty_attachment_list(
    client,
    attachment_url,
):
    response = client.get(attachment_url)

    assert response.status_code == 200
    assert response.json() == []


def test_attachment_list_order(
    client,
    attachment_url,
    storage_client,
):
    for index in range(3):
        response = upload_file(
            client,
            attachment_url,
            filename=f"file{index}.txt",
            content=f"Content {index}".encode(),
        )

        assert response.status_code == 201

    response = client.get(attachment_url)

    assert response.status_code == 200

    attachments = response.json()

    assert len(attachments) == 3

    assert [item["original_filename"] for item in attachments] == [
        "file0.txt",
        "file1.txt",
        "file2.txt",
    ]

    for item in attachments:
        assert "object_key" not in item


@pytest.mark.parametrize(
    "role",
    ["owner", "agent", "admin"],
)
def test_authorised_attachment_access(
    client,
    ticket_accounts,
    attachment_url,
    uploaded_attachment,
    storage_client,
    role,
):
    sign_in(client, ticket_accounts[role])

    response = client.get(attachment_url)

    assert response.status_code == 200
    assert response.json() == [uploaded_attachment]

    storage_client.get_object.return_value = {
        "Body": BytesIO(b"Hello World"),
    }

    attachment_id = uploaded_attachment["id"]

    response = client.get(f"{attachment_url}/{attachment_id}/download")

    assert response.status_code == 200
    assert response.content == b"Hello World"

    assert response.headers["content-type"].startswith("text/plain")

    assert "example.txt" in response.headers["content-disposition"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "private, no-store"

    uploaded_key = storage_client.put_object.call_args.kwargs["Key"]

    storage_client.get_object.assert_called_once_with(
        Bucket="test-attachments",
        Key=uploaded_key,
    )


@pytest.mark.parametrize(
    "role",
    [
        "other_customer",
        "foreign_customer",
        "foreign_agent",
        "foreign_admin",
    ],
)
def test_unauthorised_attachment_access(
    client,
    ticket_accounts,
    attachment_url,
    uploaded_attachment,
    storage_client,
    role,
):
    sign_in(client, ticket_accounts[role])

    response = client.get(attachment_url)

    assert response.status_code == 404

    attachment_id = uploaded_attachment["id"]

    response = client.get(f"{attachment_url}/{attachment_id}/download")

    assert response.status_code == 404

    storage_client.get_object.assert_not_called()

def test_missing_attachment(
    client,
    attachment_url,
    storage_client,
):
    response = client.get(f"{attachment_url}/999999/download")

    assert response.status_code == 404
    assert response.json()["detail"] == "Attachment not found"

    storage_client.get_object.assert_not_called()


def test_attachment_from_another_ticket(
    client,
    uploaded_attachment,
    storage_client,
):
    response = client.post(
        "/api/v1/tickets",
        headers={"Origin": ORIGIN},
        json={
            "title": "Another ticket",
            "description": "Checking attachment isolation.",
        },
    )

    assert response.status_code == 201

    other_ticket_id = response.json()["id"]
    attachment_id = uploaded_attachment["id"]

    response = client.get(
        f"/api/v1/tickets/{other_ticket_id}" f"/attachments/{attachment_id}/download"
    )

    assert response.status_code == 404

    storage_client.get_object.assert_not_called()


def test_missing_storage_object(
    client,
    attachment_url,
    uploaded_attachment,
    storage_client,
):
    storage_client.get_object.side_effect = ClientError(
        {
            "Error": {
                "Code": "NoSuchKey",
                "Message": "Object does not exist",
            }
        },
        "GetObject",
    )

    attachment_id = uploaded_attachment["id"]

    response = client.get(f"{attachment_url}/{attachment_id}/download")

    assert response.status_code == 503

    assert response.json()["detail"] == "Attachment storage unavailable"

    storage_client.get_object.assert_called_once()


@pytest.mark.parametrize(
    "corrupted_content, expected_detail",
    [
        (
            b"Short",
            "Attachment size mismatch",
        ),
        (
            b"Hello Earth",
            "Attachment integrity check failed",
        ),
    ],
)
def test_corrupted_attachment(
    client,
    attachment_url,
    uploaded_attachment,
    storage_client,
    corrupted_content,
    expected_detail,
):
    storage_client.get_object.return_value = {
        "Body": BytesIO(corrupted_content),
    }

    attachment_id = uploaded_attachment["id"]

    response = client.get(f"{attachment_url}/{attachment_id}/download")

    assert response.status_code == 502
    assert response.json()["detail"] == expected_detail


def test_unauthenticated_attachment_access(
    client,
    attachment_url,
    uploaded_attachment,
    storage_client,
):
    client.cookies.clear()

    response = client.get(attachment_url)

    assert response.status_code == 401

    attachment_id = uploaded_attachment["id"]

    response = client.get(f"{attachment_url}/{attachment_id}/download")

    assert response.status_code == 401

    response = upload_file(client, attachment_url)

    assert response.status_code == 401

    storage_client.get_object.assert_not_called()
    storage_client.put_object.assert_called_once()


def test_concurrent_uploads_respect_quota(storage_client):
    if engine.url.database != "supportdesk_test":
        raise RuntimeError("Run with POSTGRES_DB=supportdesk_test")

    with Session(engine) as session:
        organisation = Organisation(name="Upload race test")
        session.add(organisation)
        session.flush()

        user = User(
            organisation_id=organisation.id,
            email=f"upload-{uuid4().hex}@example.com",
            password_hash="disabled",
            role="customer",
        )

        session.add(user)
        session.flush()

        ticket = Ticket(
            organisation_id=organisation.id,
            created_by_id=user.id,
            title="Concurrent attachment test",
            description="Testing the attachment quota.",
        )

        session.add(ticket)
        session.flush()

        organisation_id = organisation.id
        user_id = user.id
        ticket_id = ticket.id

        for index in range(2):
            content = f"Existing {index}".encode()

            session.add(
                Attachment(
                    organisation_id=organisation_id,
                    ticket_id=ticket_id,
                    uploaded_by_id=user_id,
                    original_filename=f"existing{index}.txt",
                    object_key=f"test/{uuid4()}",
                    content_type="text/plain",
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                )
            )

        session.commit()

    try:
        first_upload_started = Event()
        second_connection_ready = Event()
        second_pid = []
        blocking_observed = Event()

        def send_upload(filename, second=False):
            with Session(engine) as session:
                session.execute(
                    text("SET LOCAL statement_timeout = '15s'")
                )

                account = session.get(User, user_id)

                if second:
                    second_pid.append(
                        session.scalar(text("SELECT pg_backend_pid()"))
                    )
                    second_connection_ready.set()

                file = UploadFile(
                    filename=filename,
                    file=BytesIO(filename.encode()),
                    headers=Headers(
                        {"content-type": "text/plain"}
                    ),
                )

                try:
                    upload_attachment(
                        ticket_id=ticket_id,
                        file=file,
                        user=account,
                        db=session,
                    )
                    return 201

                except HTTPException as exc:
                    assert exc.detail == "Attachment limit reached"
                    return exc.status_code

                finally:
                    file.file.close()

        def delayed_upload(**kwargs):
            first_upload_started.set()

            assert second_connection_ready.wait(timeout=10)

            deadline = monotonic() + 8

            with engine.connect() as connection:
                while monotonic() < deadline:
                    blockers = connection.scalar(
                        text("SELECT pg_blocking_pids(:pid)"),
                        {"pid": second_pid[0]},
                    )

                    if blockers:
                        blocking_observed.set()
                        return {}

                    sleep(0.05)

            raise AssertionError(
                "Second upload was not blocked by PostgreSQL"
            )

        storage_client.put_object.side_effect = delayed_upload

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(
                send_upload,
                "third.txt",
            )

            assert first_upload_started.wait(timeout=10)

            second = executor.submit(
                send_upload,
                "fourth.txt",
                True,
            )

            assert first.result(timeout=25) == 201
            assert second.result(timeout=25) == 409

        assert blocking_observed.is_set()

        storage_client.put_object.assert_called_once()

        with Session(engine) as session:
            count = session.scalar(
                select(func.count())
                .select_from(Attachment)
                .where(Attachment.ticket_id == ticket_id)
            )

            assert count == 3

    finally:
        with Session(engine) as session:
            session.execute(delete(Attachment).where(Attachment.ticket_id == ticket_id))

            session.execute(delete(Ticket).where(Ticket.id == ticket_id))

            session.execute(delete(User).where(User.id == user_id))

            session.execute(
                delete(Organisation).where(Organisation.id == organisation_id)
            )

            session.commit()


def test_visitor_sandbox_upload_does_not_write_to_storage(
    client,
    ticket_accounts,
    attachment_url,
    storage_client,
    db_connection,
):
    owner = ticket_accounts["owner"]

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as session:
        organisation = session.get(Organisation, owner["organisation_id"])
        assert organisation is not None
        organisation.demo_expires_at = datetime.now(UTC) + timedelta(minutes=5)
        session.commit()

    response = upload_file(client, attachment_url)

    assert response.status_code == 403
    assert response.json() == {
        "detail": "Uploads are disabled in visitor sandboxes",
    }
    storage_client.put_object.assert_not_called()
