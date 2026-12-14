import pytest

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from backend.auth import COOKIE_NAME, hash_token
from backend.models import LoginSession, Organisation
from backend.config import settings

AUTH_URL = "/api/v1/auth"
ORIGIN = "http://127.0.0.1:8000"


def login(client, account):
    return client.post(
        f"{AUTH_URL}/login",
        headers={"Origin": ORIGIN},
        json={
            "email": account["email"],
            "password": account["password"],
        },
    )


def test_anonymous_request_is_rejected(client):
    response = client.get(f"{AUTH_URL}/me")

    assert response.status_code == 401


@pytest.mark.parametrize("case", ["wrong_password", "unknown_email"])
def test_invalid_credentials_are_rejected(client, test_account, case):
    credentials = {
        "email": test_account["email"],
        "password": test_account["password"],
    }

    if case == "wrong_password":
        credentials["password"] = "incorrect-password"
    else:
        credentials["email"] = "missing@example.com"

    response = client.post(
        f"{AUTH_URL}/login",
        headers={"Origin": ORIGIN},
        json=credentials,
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}
    assert COOKIE_NAME not in client.cookies


def test_login_sets_cookie_and_identifies_user(client, test_account):
    response = login(client, test_account)

    assert response.status_code == 200
    assert set(response.json()) == {
        "id",
        "organisation_id",
        "email",
        "role",
        "is_demo",
    }
    assert response.json()["is_demo"] is False

    cookie_header = response.headers["set-cookie"].lower()
    assert "httponly" in cookie_header
    assert "samesite=lax" in cookie_header

    response = client.get(f"{AUTH_URL}/me")

    assert response.status_code == 200
    assert response.json() == {
        "id": test_account["id"],
        "organisation_id": test_account["organisation_id"],
        "email": test_account["email"],
        "role": test_account["role"],
        "is_demo": False,
    }


def test_forged_token_is_rejected(client):
    response = client.get(
        f"{AUTH_URL}/me",
        headers={"Cookie": f"{COOKIE_NAME}={'x' * 43}"},
    )

    assert response.status_code == 401


def test_expired_session_is_rejected(client, test_account, db_connection):
    assert login(client, test_account).status_code == 200
    token = client.cookies.get(COOKIE_NAME)

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as session:
        stored_session = session.get(LoginSession, hash_token(token))
        assert stored_session is not None

        stored_session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()

    response = client.get(f"{AUTH_URL}/me")

    assert response.status_code == 401


def test_sandbox_expiry_invalidates_existing_session(
    client,
    test_account,
    db_connection,
):
    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as session:
        organisation = session.get(
            Organisation,
            test_account["organisation_id"],
        )
        assert organisation is not None
        organisation.demo_expires_at = datetime.now(UTC) + timedelta(minutes=5)
        session.commit()

    response = login(client, test_account)
    assert response.status_code == 200
    assert response.json()["is_demo"] is True

    me_response = client.get(f"{AUTH_URL}/me")
    assert me_response.status_code == 200
    assert me_response.json()["is_demo"] is True

    cookie_parts = response.headers["set-cookie"].lower().split("; ")
    max_age = next(part for part in cookie_parts if part.startswith("max-age="))
    assert 0 < int(max_age.split("=")[1]) <= 300
    token = client.cookies.get(COOKIE_NAME)
    assert token is not None

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as session:
        organisation = session.get(
            Organisation,
            test_account["organisation_id"],
        )
        assert organisation is not None
        stored_session = session.get(LoginSession, hash_token(token))
        assert stored_session is not None
        assert stored_session.expires_at == organisation.demo_expires_at
        organisation.demo_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()

    assert client.get(f"{AUTH_URL}/me").status_code == 401


def test_logout_revokes_the_old_token(client, test_account):
    assert login(client, test_account).status_code == 200
    old_token = client.cookies.get(COOKIE_NAME)

    response = client.post(
        f"{AUTH_URL}/logout",
        headers={"Origin": ORIGIN},
    )

    assert response.status_code == 204
    assert response.content == b""
    assert COOKIE_NAME not in client.cookies

    response = client.get(
        f"{AUTH_URL}/me",
        headers={"Cookie": f"{COOKIE_NAME}={old_token}"},
    )

    assert response.status_code == 401


def test_login_replaces_the_previous_session(client, test_account):
    assert login(client, test_account).status_code == 200
    old_token = client.cookies.get(COOKIE_NAME)

    assert login(client, test_account).status_code == 200
    assert client.cookies.get(COOKIE_NAME) != old_token

    response = client.get(
        f"{AUTH_URL}/me",
        headers={"Cookie": f"{COOKIE_NAME}={old_token}"},
    )

    assert response.status_code == 401
    assert client.get(f"{AUTH_URL}/me").status_code == 200


@pytest.mark.parametrize("origin", [None, "https://attacker.example", "null"])
def test_login_rejects_untrusted_origins(client, test_account, origin):
    headers = {} if origin is None else {"Origin": origin}

    response = client.post(
        f"{AUTH_URL}/login",
        headers=headers,
        json={
            "email": test_account["email"],
            "password": test_account["password"],
        },
    )

    assert response.status_code == 403
    assert COOKIE_NAME not in client.cookies


@pytest.mark.parametrize("origin", [None, "https://attacker.example", "null"])
def test_rejected_logout_preserves_session(client, test_account, origin):
    assert login(client, test_account).status_code == 200
    headers = {} if origin is None else {"Origin": origin}

    response = client.post(
        f"{AUTH_URL}/logout",
        headers=headers,
    )

    assert response.status_code == 403
    assert client.get(f"{AUTH_URL}/me").status_code == 200


def test_demo_role_switch_rotates_session_and_keeps_ticket(client, monkeypatch):
    monkeypatch.setattr(settings, "visitor_demo_enabled", True)
    headers = {"Origin": ORIGIN}

    started = client.post("/api/v1/demo/start", headers=headers)
    assert started.status_code == 201
    customer = started.json()
    customer_token = client.cookies.get(COOKIE_NAME)
    assert customer_token is not None

    tickets = client.get("/api/v1/tickets")
    assert tickets.status_code == 200
    ticket_id = tickets.json()[0]["id"]

    switched = client.post("/api/v1/demo/role/agent", headers=headers)
    assert switched.status_code == 200
    agent = switched.json()
    assert agent["role"] == "agent"
    assert agent["is_demo"] is True
    assert agent["id"] != customer["id"]
    assert agent["organisation_id"] == customer["organisation_id"]

    agent_token = client.cookies.get(COOKIE_NAME)
    assert agent_token is not None and agent_token != customer_token
    assert client.get(f"{AUTH_URL}/me").json() == agent
    assert client.get(f"/api/v1/tickets/{ticket_id}").status_code == 200

    switched_back = client.post("/api/v1/demo/role/customer", headers=headers)
    assert switched_back.status_code == 200
    assert switched_back.json() == customer
    assert client.get(f"{AUTH_URL}/me").json() == customer

    # Replay each retired cookie after removing the current valid cookie.
    for retired_token in (customer_token, agent_token):
        client.cookies.clear()
        client.cookies.set(COOKIE_NAME, retired_token)
        assert client.get(f"{AUTH_URL}/me").status_code == 401


def test_permanent_customer_cannot_switch_demo_role(
    client,
    test_account,
    monkeypatch,
):
    monkeypatch.setattr(settings, "visitor_demo_enabled", True)
    signed_in = login(client, test_account)
    assert signed_in.status_code == 200

    response = client.post("/api/v1/demo/role/agent", headers={"Origin": ORIGIN})

    assert response.status_code == 403
    assert client.get(f"{AUTH_URL}/me").json() == signed_in.json()


def test_demo_visitor_cannot_select_admin(client, monkeypatch):
    monkeypatch.setattr(settings, "visitor_demo_enabled", True)
    headers = {"Origin": ORIGIN}
    started = client.post("/api/v1/demo/start", headers=headers)
    assert started.status_code == 201

    response = client.post("/api/v1/demo/role/admin", headers=headers)

    assert response.status_code == 422
    assert client.get(f"{AUTH_URL}/me").json() == started.json()
