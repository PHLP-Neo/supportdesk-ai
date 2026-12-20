from unittest.mock import Mock

import pytest
import json
import logging

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from backend.database import get_db
from backend.main import app


@pytest.mark.parametrize("database_available", [True, False])
def test_readiness_checks_database_without_affecting_liveness(
    monkeypatch, database_available
):
    db = Mock()
    if not database_available:
        db.execute.side_effect = OperationalError(
            "SELECT 1", None, RuntimeError("Database connection failed")
        )

    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}
        db.execute.assert_not_called()

        ready = client.get("/ready")
        if database_available:
            assert ready.status_code == 200
            assert ready.json() == {"status": "ready"}
        else:
            assert ready.status_code == 503
            assert ready.json() == {"detail": "Database unavailable"}

    db.execute.assert_called_once()
    assert str(db.execute.call_args.args[0]) == "SELECT 1"


def test_request_log_correlates_with_response_header(caplog):
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        with TestClient(app) as client:
            response = client.get("/health?probe=private-test-value")

    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    assert request_id

    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "uvicorn.error"
        and record.getMessage().startswith('{"event": "http_request"')
    ]
    assert len(events) == 1
    event = events[0]
    assert event["request_id"] == request_id
    assert event["route"] == "/health"
    assert event["status"] == 200
    assert event["duration_ms"] >= 0
    assert "private-test-value" not in json.dumps(event)
