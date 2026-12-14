from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from backend.demo_sandbox import cleanup_expired_sandboxes, provision_sandbox
from backend.models import Organisation, User
from backend import demo_routes
from backend.config import settings
from backend.auth import COOKIE_NAME

def test_cleanup_removes_only_expired_sandboxes(db_connection, test_account):
    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        expired, former_customer, _ = provision_sandbox(db)
        active, current_customer, _ = provision_sandbox(db)
        now = datetime.now(UTC)

        expired.demo_expires_at = now - timedelta(seconds=1)
        db.flush()

        expired_id = expired.id
        active_id = active.id
        former_customer_id = former_customer.id
        current_customer_id = current_customer.id

        assert cleanup_expired_sandboxes(db, now) == 1
        assert db.get(Organisation, expired_id) is None
        assert db.get(User, former_customer_id) is None

        assert db.get(Organisation, active_id) is not None
        assert db.get(User, current_customer_id) is not None
        assert db.get(Organisation, test_account["organisation_id"]) is not None
        assert db.get(User, test_account["id"]) is not None

        assert cleanup_expired_sandboxes(db, now) == 0


def test_start_demo_reclaims_expired_slot(client, db_connection, monkeypatch):
    monkeypatch.setattr(settings, "visitor_demo_enabled", True)
    monkeypatch.setattr(demo_routes, "MAX_RETAINED_SANDBOXES", 1)
    headers = {"Origin": "http://127.0.0.1:8000"}

    first = client.post("/api/v1/demo/start", headers=headers)
    assert first.status_code == 201
    first_org_id = first.json()["organisation_id"]

    original_cookie = client.cookies.get(COOKIE_NAME)
    assert original_cookie is not None

    reused = client.post("/api/v1/demo/start", headers=headers)
    assert reused.status_code == 200
    assert reused.json() == first.json()
    assert "set-cookie" not in reused.headers
    assert client.cookies.get(COOKIE_NAME) == original_cookie

    client.cookies.clear()

    full = client.post("/api/v1/demo/start", headers=headers)
    assert full.status_code == 503
    assert full.json()["detail"] == "Visitor demo is at capacity"

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        organisation = db.get(Organisation, first_org_id)
        assert organisation is not None
        organisation.demo_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    second = client.post("/api/v1/demo/start", headers=headers)
    assert second.status_code == 201
    assert second.json()["organisation_id"] != first_org_id

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json() == second.json()

    with Session(bind=db_connection) as db:
        assert db.get(Organisation, first_org_id) is None
