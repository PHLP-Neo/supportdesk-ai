import pytest

from botocore.exceptions import ClientError
from sqlalchemy.exc import OperationalError

from unittest.mock import MagicMock

from backend import reconcile_attachments


def run_reconciliation(monkeypatch, database_keys, storage_keys):
    mock_engine = MagicMock()
    connection = mock_engine.connect.return_value.__enter__.return_value

    connection.execute.return_value.scalars.return_value = database_keys

    mock_client = MagicMock()
    paginator = mock_client.get_paginator.return_value

    paginator.paginate.return_value = [
        {"Contents": [{"Key": key} for key in storage_keys]}
    ]

    monkeypatch.setattr(reconcile_attachments, "engine", mock_engine)

    monkeypatch.setattr(
        reconcile_attachments,
        "StorageSettings",
        lambda: MagicMock(storage_bucket="test-attachments"),
    )

    monkeypatch.setattr(
        reconcile_attachments,
        "create_storage_client",
        lambda settings: mock_client,
    )

    reconcile_attachments.main()

    mock_client.delete_object.assert_not_called()


def test_empty_storage(monkeypatch, capsys):
    run_reconciliation(monkeypatch, [], [])

    output = capsys.readouterr().out

    assert "Orphan candidates: 0" in output
    assert "Missing object candidates: 0" in output


def test_matching_objects(monkeypatch, capsys):
    keys = ["organisations/1/tickets/1/file-a"]

    run_reconciliation(monkeypatch, keys, keys)

    output = capsys.readouterr().out

    assert "Orphan candidates: 0" in output
    assert "Missing object candidates: 0" in output


def test_orphaned_object(monkeypatch, capsys):
    key = "organisations/1/tickets/1/orphan"

    run_reconciliation(monkeypatch, [], [key])

    output = capsys.readouterr().out

    assert "Orphan candidates: 1" in output
    assert f"ORPHAN: {key}" in output


def test_missing_object(monkeypatch, capsys):
    key = "organisations/1/tickets/1/missing"

    run_reconciliation(monkeypatch, [key], [])

    output = capsys.readouterr().out

    assert "Missing object candidates: 1" in output
    assert f"MISSING: {key}" in output


def test_mixed_objects(monkeypatch, capsys):
    run_reconciliation(
        monkeypatch,
        ["shared", "missing"],
        ["shared", "orphan"],
    )

    output = capsys.readouterr().out

    assert "Orphan candidates: 1" in output
    assert "Missing object candidates: 1" in output
    assert "ORPHAN: orphan" in output
    assert "MISSING: missing" in output


def test_multiple_storage_pages(monkeypatch, capsys):
    mock_engine = MagicMock()
    connection = mock_engine.connect.return_value.__enter__.return_value

    connection.execute.return_value.scalars.return_value = [
        "file-a",
        "file-b",
    ]

    mock_client = MagicMock()
    paginator = mock_client.get_paginator.return_value

    paginator.paginate.return_value = [
        {"Contents": [{"Key": "file-a"}]},
        {"Contents": [{"Key": "file-b"}]},
        {"Contents": [{"Key": "file-c"}]},
        {},
    ]

    monkeypatch.setattr(reconcile_attachments, "engine", mock_engine)

    monkeypatch.setattr(
        reconcile_attachments,
        "StorageSettings",
        lambda: MagicMock(storage_bucket="test-attachments"),
    )

    monkeypatch.setattr(
        reconcile_attachments,
        "create_storage_client",
        lambda settings: mock_client,
    )

    reconcile_attachments.main()

    output = capsys.readouterr().out

    assert "Stored objects: 3" in output
    assert "Orphan candidates: 1" in output
    assert "Missing object candidates: 0" in output
    assert "ORPHAN: file-c" in output

    mock_client.get_paginator.assert_called_once_with("list_objects_v2")

    paginator.paginate.assert_called_once_with(
        Bucket="test-attachments",
        Prefix="organisations/",
    )

    mock_client.delete_object.assert_not_called()


def test_storage_failure(monkeypatch, capsys):
    mock_engine = MagicMock()
    connection = mock_engine.connect.return_value.__enter__.return_value

    connection.execute.return_value.scalars.return_value = ["file-a"]

    mock_client = MagicMock()
    paginator = mock_client.get_paginator.return_value

    paginator.paginate.side_effect = ClientError(
        {
            "Error": {
                "Code": "AccessDenied",
                "Message": "Access denied",
            }
        },
        "ListObjectsV2",
    )

    monkeypatch.setattr(reconcile_attachments, "engine", mock_engine)

    monkeypatch.setattr(
        reconcile_attachments,
        "StorageSettings",
        lambda: MagicMock(storage_bucket="test-attachments"),
    )

    monkeypatch.setattr(
        reconcile_attachments,
        "create_storage_client",
        lambda settings: mock_client,
    )

    with pytest.raises(ClientError):
        reconcile_attachments.main()

    output = capsys.readouterr().out

    assert "MISSING:" not in output
    assert "ORPHAN:" not in output

    mock_client.delete_object.assert_not_called()


def test_database_failure(monkeypatch, capsys):
    mock_engine = MagicMock()

    mock_engine.connect.side_effect = OperationalError(
        "SELECT",
        {},
        Exception("Database unavailable"),
    )

    mock_client = MagicMock()

    monkeypatch.setattr(reconcile_attachments, "engine", mock_engine)

    monkeypatch.setattr(
        reconcile_attachments,
        "StorageSettings",
        lambda: MagicMock(storage_bucket="test-attachments"),
    )

    monkeypatch.setattr(
        reconcile_attachments,
        "create_storage_client",
        lambda settings: mock_client,
    )

    with pytest.raises(OperationalError):
        reconcile_attachments.main()

    output = capsys.readouterr().out

    assert "MISSING:" not in output
    assert "ORPHAN:" not in output

    mock_client.get_paginator.assert_not_called()
    mock_client.delete_object.assert_not_called()
