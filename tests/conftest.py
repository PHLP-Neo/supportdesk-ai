import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.database import engine, get_db
from backend.main import app
from backend.models import Organisation, User
from backend.security import hash_password
from backend.config import settings

@pytest.fixture
def db_connection():
    if engine.url.database != "supportdesk_test":
        raise RuntimeError("Run tests with POSTGRES_DB=supportdesk_test")

    with engine.connect() as connection:
        transaction = connection.begin()

        try:
            yield connection
        finally:
            transaction.rollback()


@pytest.fixture
def test_account(db_connection):
    password = "test-only-password-123"

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as session:
        organisation = Organisation(name="Authentication test organisation")
        session.add(organisation)
        session.flush()

        user = User(
            organisation_id=organisation.id,
            email="auth-test@example.com",
            password_hash=hash_password(password),
            role="customer",
        )
        session.add(user)
        session.flush()

        account = {
            "id": user.id,
            "organisation_id": organisation.id,
            "email": user.email,
            "role": user.role,
            "password": password,
        }

        session.commit()

    return account


@pytest.fixture
def client(db_connection, test_account, monkeypatch):
    monkeypatch.setattr(
        settings,
        "allowed_origins",
        ["http://127.0.0.1:8000"],
    )
    monkeypatch.setattr(
        settings,
        "session_cookie_secure",
        False,
    )

    def override_get_db():
        with Session(
            bind=db_connection,
            join_transaction_mode="create_savepoint",
        ) as session:
            yield session

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(
            app,
            base_url="http://127.0.0.1:8000",
        ) as test_client:
            yield test_client
    finally:
        app.dependency_overrides = previous_overrides


@pytest.fixture
def ticket_accounts(db_connection, test_account):
    accounts = {"owner": test_account}

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as session:
        other_organisation = Organisation(name="Other test organisation")
        session.add(other_organisation)
        session.flush()

        definitions = [
            ("other_customer", test_account["organisation_id"], "customer"),
            ("agent", test_account["organisation_id"], "agent"),
            ("admin", test_account["organisation_id"], "admin"),
            ("foreign_customer", other_organisation.id, "customer"),
            ("foreign_agent", other_organisation.id, "agent"),
            ("foreign_admin", other_organisation.id, "admin"),
        ]

        for key, organisation_id, role in definitions:
            user = User(
                organisation_id=organisation_id,
                email=f"tickets-{key}@example.com",
                password_hash=hash_password(test_account["password"]),
                role=role,
            )
            session.add(user)
            session.flush()

            accounts[key] = {
                "id": user.id,
                "organisation_id": organisation_id,
                "email": user.email,
                "role": role,
                "password": test_account["password"],
            }

        session.commit()

    return accounts
