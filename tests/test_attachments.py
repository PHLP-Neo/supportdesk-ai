import hashlib
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from backend.models import Attachment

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
