import pytest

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
def history_ticket(client, ticket_accounts):
    sign_in(client, ticket_accounts["owner"])

    response = client.post(
        "/api/v1/tickets",
        headers={"Origin": ORIGIN},
        json={
            "title": "History test",
            "description": "Check access to ticket changes.",
        },
    )
    assert response.status_code == 201
    ticket = response.json()

    sign_in(client, ticket_accounts["agent"])

    for change in [
        {"priority": "high"},
        {"status": "in_progress"},
    ]:
        response = client.patch(
            f"/api/v1/tickets/{ticket['id']}",
            headers={"Origin": ORIGIN},
            json={"version": ticket["version"], **change},
        )
        assert response.status_code == 200
        ticket = response.json()

    return ticket


@pytest.mark.parametrize(
    ("account_name", "expected_status"),
    [
        ("owner", 200),
        ("agent", 200),
        ("admin", 200),
        ("other_customer", 404),
        ("foreign_customer", 404),
        ("foreign_agent", 404),
        ("foreign_admin", 404),
    ],
)
def test_history_permissions(
    client,
    ticket_accounts,
    history_ticket,
    account_name,
    expected_status,
):
    sign_in(client, ticket_accounts[account_name])

    response = client.get(f"/api/v1/tickets/{history_ticket['id']}/history")
    assert response.status_code == expected_status

    if expected_status != 200:
        return

    events = response.json()
    assert len(events) == 2

    assert [(event["version_before"], event["version_after"]) for event in events] == [
        (1, 2),
        (2, 3),
    ]

    for event in events:
        assert event["ticket_id"] == history_ticket["id"]
        assert event["organisation_id"] == history_ticket["organisation_id"]
        assert event["actor_id"] == ticket_accounts["agent"]["id"]
        assert event["created_at"]

    assert events[0]["changes"] == {"priority": {"before": "normal", "after": "high"}}
    assert events[1]["changes"] == {
        "status": {"before": "open", "after": "in_progress"}
    }


def test_history_pagination(client, history_ticket):
    path = f"/api/v1/tickets/{history_ticket['id']}/history"

    def get_page(offset):
        response = client.get(
            path,
            params={"limit": 1, "offset": offset},
        )
        assert response.status_code == 200
        return response.json()

    first_page = get_page(0)
    second_page = get_page(1)

    assert len(first_page) == 1
    assert len(second_page) == 1
    assert first_page[0]["version_after"] == 2
    assert second_page[0]["version_after"] == 3
    assert first_page[0]["id"] != second_page[0]["id"]

    assert get_page(0) == first_page
    assert get_page(2) == []


def test_history_requires_login(client, history_ticket):
    client.cookies.clear()

    response = client.get(f"/api/v1/tickets/{history_ticket['id']}/history")
    assert response.status_code == 401


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
    ],
)
def test_history_rejects_invalid_pagination(
    client,
    history_ticket,
    params,
):
    response = client.get(
        f"/api/v1/tickets/{history_ticket['id']}/history",
        params=params,
    )
    assert response.status_code == 422


def test_missing_ticket_history_returns_404(client, history_ticket):
    response = client.get("/api/v1/tickets/2147483647/history")
    assert response.status_code == 404


def test_history_does_not_expose_internal_notes(
    client,
    ticket_accounts,
    history_ticket,
):
    ticket_id = history_ticket["id"]
    secret = "Internal investigation: do not show this to customers."

    response = client.post(
        f"/api/v1/tickets/{ticket_id}/comments",
        headers={"Origin": ORIGIN},
        json={"body": secret, "is_internal": True},
    )
    assert response.status_code == 201

    sign_in(client, ticket_accounts["owner"])

    response = client.get(f"/api/v1/tickets/{ticket_id}/history")
    assert response.status_code == 200
    assert len(response.json()) == 2
    assert secret not in response.text

    assert [event["changes"] for event in response.json()] == [
        {"priority": {"before": "normal", "after": "high"}},
        {"status": {"before": "open", "after": "in_progress"}},
    ]


def test_history_is_scoped_to_one_ticket(client, history_ticket):
    response = client.post(
        "/api/v1/tickets",
        headers={"Origin": ORIGIN},
        json={
            "title": "Another ticket",
            "description": "This ticket has separate history.",
        },
    )
    assert response.status_code == 201
    other_ticket = response.json()

    other_path = f"/api/v1/tickets/{other_ticket['id']}/history"
    response = client.get(other_path)
    assert response.status_code == 200
    assert response.json() == []

    response = client.patch(
        f"/api/v1/tickets/{other_ticket['id']}",
        headers={"Origin": ORIGIN},
        json={
            "version": other_ticket["version"],
            "priority": "urgent",
        },
    )
    assert response.status_code == 200

    response = client.get(other_path)
    assert response.status_code == 200
    other_events = response.json()

    assert len(other_events) == 1
    assert other_events[0]["ticket_id"] == other_ticket["id"]
    assert other_events[0]["changes"] == {
        "priority": {"before": "normal", "after": "urgent"}
    }

    response = client.get(f"/api/v1/tickets/{history_ticket['id']}/history")
    assert response.status_code == 200
    original_events = response.json()

    assert len(original_events) == 2
    assert all(event["ticket_id"] == history_ticket["id"] for event in original_events)
