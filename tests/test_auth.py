import pytest

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import COOKIE_NAME, hash_token
from backend.models import LoginSession, Organisation, Comment, Ticket
from backend.config import settings

from pydantic import AnyHttpUrl, SecretStr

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


def test_admin_can_issue_an_invitation(client, ticket_accounts, db_connection):
    from sqlalchemy import select

    from backend.models import OrganisationInvitation

    url = f"{AUTH_URL}/invitations"
    headers = {"Origin": ORIGIN}
    payload = {"email": "New.Teammate@example.com"}

    assert client.post(url, headers=headers, json=payload).status_code == 401
    assert login(client, ticket_accounts["agent"]).status_code == 200
    assert client.post(url, headers=headers, json=payload).status_code == 403

    admin = ticket_accounts["admin"]
    assert login(client, admin).status_code == 200
    foreign_scope = {
        **payload,
        "organisation_id": ticket_accounts["foreign_admin"]["organisation_id"],
    }
    assert client.post(url, headers=headers, json=foreign_scope).status_code == 422

    response = client.post(url, headers=headers, json=payload)
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["email"] == "new.teammate@example.com"
    assert body["role"] == "customer"

    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as db:
        row = db.execute(select(OrganisationInvitation)).scalar_one()
        assert row.organisation_id == admin["organisation_id"]
        assert row.created_by_id == admin["id"]
        assert row.token_hash == hash_token(body["token"])
        assert row.accepted_at is None


def test_invitation_can_be_accepted_only_once(client, ticket_accounts):
    url = f"{AUTH_URL}/invitations"
    headers = {"Origin": ORIGIN}
    admin = ticket_accounts["admin"]

    assert login(client, admin).status_code == 200
    issued = client.post(
        url,
        headers=headers,
        json={"email": "invited-agent@example.com", "role": "agent"},
    )
    assert issued.status_code == 201
    assert client.post(f"{AUTH_URL}/logout", headers=headers).status_code == 204

    password = "invited-agent-test-password"
    payload = {"token": issued.json()["token"], "password": password}
    accepted = client.post(f"{url}/accept", headers=headers, json=payload)
    assert accepted.status_code == 201
    assert accepted.json()["organisation_id"] == admin["organisation_id"]
    assert accepted.json()["email"] == "invited-agent@example.com"
    assert accepted.json()["role"] == "agent"

    reused = client.post(f"{url}/accept", headers=headers, json=payload)
    assert reused.status_code == 400

    assert (
        login(
            client,
            {
                "email": "invited-agent@example.com",
                "password": password,
            },
        ).status_code
        == 200
    )


def test_expired_invitation_cannot_be_accepted(
    client,
    ticket_accounts,
    db_connection,
):
    from sqlalchemy import select

    from backend.models import OrganisationInvitation

    url = f"{AUTH_URL}/invitations"
    headers = {"Origin": ORIGIN}
    assert login(client, ticket_accounts["admin"]).status_code == 200
    issued = client.post(url, headers=headers, json={"email": "expired@example.com"})
    assert issued.status_code == 201

    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as db:
        row = db.execute(select(OrganisationInvitation)).scalar_one()
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()

    response = client.post(
        f"{url}/accept",
        headers=headers,
        json={"token": issued.json()["token"], "password": "expired-test-password"},
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid or expired invitation"}


def test_direct_signup_is_unavailable(client, monkeypatch):
    monkeypatch.setattr(settings, "registration_enabled", True)
    response = client.post(
        f"{AUTH_URL}/register",
        headers={"Origin": ORIGIN},
        json={
            "organisation_name": "Direct signup",
            "email": "direct@example.com",
            "password": "direct-test-password",
        },
    )
    assert response.status_code == 404


@pytest.mark.parametrize("expired", [False, True])
def test_registration_activation(client, db_connection, monkeypatch, expired):
    import secrets

    from backend.models import PendingRegistration

    monkeypatch.setattr(settings, "registration_enabled", True)
    token = secrets.token_urlsafe(32)
    email = "activation-admin@example.com"
    password = "activation-test-password"
    expiry = timedelta(minutes=-5 if expired else 30)

    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as db:
        db.add(
            PendingRegistration(
                email=email,
                organisation_name="Activation test workspace",
                token_hash=hash_token(token),
                expires_at=datetime.now(UTC) + expiry,
            )
        )
        db.commit()

    credentials = {"email": email, "password": password}
    assert login(client, credentials).status_code == 401

    url = f"{AUTH_URL}/register/activate"
    headers = {"Origin": ORIGIN}
    payload = {"token": token, "password": password}
    response = client.post(url, headers=headers, json=payload)

    if expired:
        assert response.status_code == 400
        assert login(client, credentials).status_code == 401
    else:
        assert response.status_code == 201
        assert response.json()["email"] == email
        assert response.json()["role"] == "admin"
        assert client.post(url, headers=headers, json=payload).status_code == 400
        assert login(client, credentials).status_code == 200


def test_registration_request_sends_one_activation_link(
    client, test_account, monkeypatch, db_connection,
):
    from backend import auth
    from sqlalchemy import select
    from backend.models import PendingRegistration

    sent = []
    monkeypatch.setattr(settings, "registration_enabled", True)
    monkeypatch.setattr(
        auth,
        "send_registration_activation",
        lambda email, token: sent.append((email, token)),
    )

    url = f"{AUTH_URL}/register/request"
    headers = {"Origin": ORIGIN}
    payload = {"organisation_name": "Email test", "email": "Activation@example.com"}
    requests = (payload, payload, {**payload, "email": test_account["email"]})
    for index, request in enumerate(requests):
        response = client.post(url, headers=headers, json=request)
        assert response.status_code == 202
        assert response.json() == {"status": "check_email"}

        if index == 0:
            with Session(
                bind=db_connection, join_transaction_mode="create_savepoint"
            ) as db:
                pending = db.scalars(select(PendingRegistration)).one()
                pending.created_at = datetime.now(UTC) - timedelta(minutes=5)
                db.commit()

    ((email, token),) = sent
    assert email == "activation@example.com"

    password = "activation-request-test-password"
    assert login(client, {"email": email, "password": password}).status_code == 401

    activated = client.post(
        f"{AUTH_URL}/register/activate",
        headers=headers,
        json={"token": token, "password": password},
    )
    assert activated.status_code == 201
    assert activated.json()["role"] == "admin"


def test_account_directory_is_admin_only_and_organisation_scoped(
    client, ticket_accounts
):
    url = "/api/v1/accounts"
    assert client.get(url).status_code == 401

    for name in ("owner", "agent"):
        assert login(client, ticket_accounts[name]).status_code == 200
        assert client.get(url).status_code == 403

    def expected_accounts(admin):
        organisation_id = ticket_accounts[admin]["organisation_id"]
        return sorted(
            [
                {field: account[field] for field in ("id", "email", "role")}
                for account in ticket_accounts.values()
                if account["organisation_id"] == organisation_id
            ],
            key=lambda account: (account["email"], account["id"]),
        )

    assert login(client, ticket_accounts["admin"]).status_code == 200
    expected = expected_accounts("admin")

    first_page = client.get(url, params={"limit": 2, "offset": 0})
    second_page = client.get(url, params={"limit": 2, "offset": 2})

    assert first_page.status_code == 200
    assert second_page.status_code == 200
    assert first_page.json() == expected[:2]
    assert second_page.json() == expected[2:4]

    assert login(client, ticket_accounts["foreign_admin"]).status_code == 200
    response = client.get(url)
    assert response.status_code == 200
    assert response.json() == expected_accounts("foreign_admin")


def test_account_role_change_revokes_session_and_preserves_comment_roles(
    client, ticket_accounts, db_connection
):
    owner = ticket_accounts["owner"]
    url = f"/api/v1/accounts/{owner['id']}/role"
    headers = {"Origin": ORIGIN}

    with Session(
        bind=db_connection, join_transaction_mode="create_savepoint"
    ) as db, db.begin():
        ticket = Ticket(
            organisation_id=owner["organisation_id"],
            created_by_id=owner["id"],
            title="Role change fixture",
            description="Verify that historical comment roles remain stable.",
        )
        db.add(ticket)
        db.flush()
        ticket_id = ticket.id
        db.add(
            Comment(
                organisation_id=owner["organisation_id"],
                ticket_id=ticket_id,
                author_id=owner["id"],
                body="Legacy customer comment.",
                is_internal=False,
            )
        )

    assert login(client, ticket_accounts["agent"]).status_code == 200
    assert client.patch(url, json={"role": "agent"}, headers=headers).status_code == 403

    assert login(client, ticket_accounts["foreign_admin"]).status_code == 200
    assert client.patch(url, json={"role": "agent"}, headers=headers).status_code == 404

    assert login(client, owner).status_code == 200
    old_token = client.cookies.get(COOKIE_NAME)
    assert old_token
    client.cookies.clear()

    admin = ticket_accounts["admin"]
    assert login(client, admin).status_code == 200
    assert (
        client.patch(
            f"/api/v1/accounts/{admin['id']}/role",
            json={"role": "customer"},
            headers=headers,
        ).status_code
        == 409
    )

    changed = client.patch(url, json={"role": "agent"}, headers=headers)
    assert changed.status_code == 200
    assert changed.json() == {
        "id": owner["id"],
        "email": owner["email"],
        "role": "agent",
    }

    client.cookies.clear()
    assert (
        client.get(
            f"{AUTH_URL}/me", headers={"Cookie": f"{COOKIE_NAME}={old_token}"}
        ).status_code
        == 401
    )

    signed_in = login(client, owner)
    assert signed_in.status_code == 200
    assert signed_in.json()["role"] == "agent"
    assert (
        client.post(
            f"/api/v1/tickets/{ticket_id}/comments",
            headers=headers,
            json={"body": "Public reply after promotion."},
        ).status_code
        == 201
    )

    with Session(bind=db_connection) as db:
        roles = db.scalars(
            select(Comment.author_role)
            .where(Comment.ticket_id == ticket_id)
            .order_by(Comment.id)
        ).all()
        assert roles == ["customer", "agent"]


def test_resolution_webhook_settings_are_admin_scoped_and_allowlisted(
    client, ticket_accounts, monkeypatch
):
    monkeypatch.setattr(
        settings,
        "resolution_webhook_url",
        AnyHttpUrl("https://receiver.example.test/hook"),
    )
    monkeypatch.setattr(
        settings, "resolution_webhook_secret", SecretStr("local-test-only")
    )

    url = "/api/v1/integrations/resolution-webhook"
    headers = {"Origin": ORIGIN}
    approved = {"destination": "resolution-webhook"}
    choices = [{"id": "resolution-webhook", "label": "Ticket resolution receiver"}]

    assert client.get(url).status_code == 401

    assert login(client, ticket_accounts["agent"]).status_code == 200
    assert client.get(url).status_code == 403
    assert client.put(url, json=approved, headers=headers).status_code == 403

    assert login(client, ticket_accounts["admin"]).status_code == 200
    initial = client.get(url)
    assert initial.status_code == 200
    assert initial.json() == {"destination": None, "approved_destinations": choices}

    invalid = client.put(
        url, json={"destination": "https://example.test/hook"}, headers=headers
    )
    assert invalid.status_code == 422

    saved = client.put(url, json=approved, headers=headers)
    assert saved.status_code == 200
    assert saved.json() == {**approved, "approved_destinations": choices}

    assert login(client, ticket_accounts["foreign_admin"]).status_code == 200
    foreign = client.get(url)
    assert foreign.status_code == 200
    assert foreign.json() == {"destination": None, "approved_destinations": choices}

    assert login(client, ticket_accounts["admin"]).status_code == 200
    assert client.get(url).json() == saved.json()

    monkeypatch.setattr(settings, "resolution_webhook_url", None)
    assert client.put(url, json=approved, headers=headers).status_code == 422
    disabled = client.put(url, json={"destination": None}, headers=headers)
    assert disabled.status_code == 200
    assert disabled.json() == {"destination": None, "approved_destinations": []}
