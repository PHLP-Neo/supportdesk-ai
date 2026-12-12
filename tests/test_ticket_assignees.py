import pytest

from sqlalchemy.orm import Session

from backend.models import User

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
def assignment_ticket(client, ticket_accounts):
    sign_in(client, ticket_accounts["owner"])

    response = client.post(
        "/api/v1/tickets",
        headers={"Origin": ORIGIN},
        json={
            "title": "Assignment test",
            "description": "Check eligible agents.",
        },
    )
    assert response.status_code == 201

    return response.json()


@pytest.mark.parametrize(
    ("account_name", "expected_status"),
    [
        ("agent", 200),
        ("admin", 200),
        ("owner", 403),
        ("other_customer", 404),
        ("foreign_customer", 404),
        ("foreign_agent", 404),
        ("foreign_admin", 404),
    ],
)
def test_assignee_permissions_and_results(
    client,
    ticket_accounts,
    assignment_ticket,
    account_name,
    expected_status,
):
    sign_in(client, ticket_accounts[account_name])

    response = client.get(f"/api/v1/tickets/{assignment_ticket['id']}/assignees")
    assert response.status_code == expected_status

    if expected_status != 200:
        return

    agent = ticket_accounts["agent"]

    assert response.json() == [
        {
            "id": agent["id"],
            "email": agent["email"],
        }
    ]


def test_assignees_require_login(client, assignment_ticket):
    client.cookies.clear()

    response = client.get(f"/api/v1/tickets/{assignment_ticket['id']}/assignees")
    assert response.status_code == 401


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
    ],
)
def test_assignees_reject_invalid_pagination(
    client,
    ticket_accounts,
    assignment_ticket,
    params,
):
    sign_in(client, ticket_accounts["agent"])

    response = client.get(
        f"/api/v1/tickets/{assignment_ticket['id']}/assignees",
        params=params,
    )
    assert response.status_code == 422


def test_missing_ticket_assignees_return_404(
    client,
    ticket_accounts,
    assignment_ticket,
):
    sign_in(client, ticket_accounts["agent"])

    response = client.get("/api/v1/tickets/2147483647/assignees")
    assert response.status_code == 404


def test_assignee_pagination(
    client,
    ticket_accounts,
    assignment_ticket,
    db_connection,
):
    agent = ticket_accounts["agent"]

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as session:
        existing_agent = session.get(User, agent["id"])

        second_agent = User(
            organisation_id=agent["organisation_id"],
            email="aaa-second-agent@example.com",
            password_hash=existing_agent.password_hash,
            role="agent",
        )
        session.add(second_agent)
        session.flush()

        expected_agents = [
            {
                "id": second_agent.id,
                "email": second_agent.email,
            },
            {
                "id": agent["id"],
                "email": agent["email"],
            },
        ]

        session.commit()

    sign_in(client, agent)

    path = f"/api/v1/tickets/{assignment_ticket['id']}/assignees"

    def get_page(offset):
        response = client.get(
            path,
            params={"limit": 1, "offset": offset},
        )
        assert response.status_code == 200
        return response.json()

    first_page = get_page(0)
    second_page = get_page(1)

    assert first_page == [expected_agents[0]]
    assert second_page == [expected_agents[1]]
    assert get_page(0) == first_page
    assert get_page(2) == []
