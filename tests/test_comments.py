import pytest
from sqlalchemy.orm import Session

from backend.models import Comment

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
def ticket_url(client, ticket_accounts):
    sign_in(client, ticket_accounts["owner"])

    response = client.post(
        "/api/v1/tickets",
        headers={"Origin": ORIGIN},
        json={
            "title": "Comment test",
            "description": "A ticket for checking replies and notes.",
        },
    )

    assert response.status_code == 201
    ticket_id = response.json()["id"]

    return f"/api/v1/tickets/{ticket_id}/comments"


def test_customer_reply_is_persisted(
    client,
    ticket_accounts,
    ticket_url,
    db_connection,
):
    response = client.post(
        ticket_url,
        headers={"Origin": ORIGIN},
        json={"body": "Please help with this issue."},
    )

    assert response.status_code == 201
    comment = response.json()

    assert comment["body"] == "Please help with this issue."
    assert comment["is_internal"] is False
    assert comment["author_id"] == ticket_accounts["owner"]["id"]
    assert comment["organisation_id"] == ticket_accounts["owner"]["organisation_id"]

    with Session(bind=db_connection) as session:
        stored = session.get(Comment, comment["id"])
        assert stored is not None
        assert stored.body == comment["body"]
        assert stored.author_id == comment["author_id"]

    listing = client.get(ticket_url)

    assert listing.status_code == 200
    assert listing.json() == [comment]


def test_customer_cannot_create_internal_note(client, ticket_url):
    response = client.post(
        ticket_url,
        headers={"Origin": ORIGIN},
        json={
            "body": "Customer attempting to write an internal note.",
            "is_internal": True,
        },
    )

    assert response.status_code == 403

    listing = client.get(ticket_url)
    assert listing.status_code == 200
    assert listing.json() == []


@pytest.mark.parametrize("staff_role", ["agent", "admin"])
def test_internal_notes_are_hidden_before_customer_pagination(
    client,
    ticket_accounts,
    ticket_url,
    staff_role,
):
    first = client.post(
        ticket_url,
        headers={"Origin": ORIGIN},
        json={"body": "Customer public reply."},
    )
    assert first.status_code == 201

    sign_in(client, ticket_accounts[staff_role])

    internal = client.post(
        ticket_url,
        headers={"Origin": ORIGIN},
        json={
            "body": "Private staff investigation.",
            "is_internal": True,
        },
    )
    assert internal.status_code == 201
    assert internal.json()["is_internal"] is True

    second = client.post(
        ticket_url,
        headers={"Origin": ORIGIN},
        json={"body": "Staff public reply."},
    )
    assert second.status_code == 201

    staff_listing = client.get(ticket_url)
    assert staff_listing.status_code == 200
    assert [item["id"] for item in staff_listing.json()] == [
        first.json()["id"],
        internal.json()["id"],
        second.json()["id"],
    ]

    sign_in(client, ticket_accounts["owner"])

    customer_first = client.get(
        ticket_url,
        params={"limit": 1, "offset": 0},
    )
    customer_second = client.get(
        ticket_url,
        params={"limit": 1, "offset": 1},
    )
    customer_end = client.get(
        ticket_url,
        params={"limit": 1, "offset": 2},
    )

    for response in [customer_first, customer_second, customer_end]:
        assert response.status_code == 200
        assert "Private staff investigation." not in response.text

    assert customer_first.json() == [first.json()]
    assert customer_second.json() == [second.json()]
    assert customer_end.json() == []


@pytest.mark.parametrize(
    "viewer",
    [
        "other_customer",
        "foreign_customer",
        "foreign_agent",
        "foreign_admin",
    ],
)


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_inaccessible_ticket_comments_are_rejected(
    client,
    ticket_accounts,
    ticket_url,
    viewer,
    method,
):
    sign_in(client, ticket_accounts[viewer])

    response = client.request(
        method,
        ticket_url,
        headers={"Origin": ORIGIN},
        json={"body": "Unauthorised reply."} if method == "POST" else None,
    )

    assert response.status_code == 404

    sign_in(client, ticket_accounts["owner"])
    assert client.get(ticket_url).json() == []


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_comment_endpoints_require_login(client, ticket_url, method):
    client.cookies.clear()

    response = client.request(
        method,
        ticket_url,
        headers={"Origin": ORIGIN},
        json={"body": "Anonymous reply."} if method == "POST" else None,
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"body": ""},
        {"body": " \t\n"},
        {"body": "x" * 20001},
        {"body": "Example", "organisation_id": 999},
        {"body": "Example", "author_id": 999},
        {"body": "Example", "ticket_id": 999},
    ],
)
def test_invalid_comment_payload_is_rejected(client, ticket_url, payload):
    response = client.post(
        ticket_url,
        headers={"Origin": ORIGIN},
        json=payload,
    )

    assert response.status_code == 422
    assert client.get(ticket_url).json() == []


@pytest.mark.parametrize(
    "origin",
    [None, "https://attacker.example", "null"],
)
def test_comment_creation_requires_trusted_origin(
    client,
    ticket_url,
    origin,
):
    headers = {} if origin is None else {"Origin": origin}

    response = client.post(
        ticket_url,
        headers=headers,
        json={"body": "Reply from an untrusted origin."},
    )

    assert response.status_code == 403
    assert client.get(ticket_url).json() == []


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
    ],
)
def test_comment_pagination_bounds_are_validated(
    client,
    ticket_url,
    params,
):
    response = client.get(ticket_url, params=params)

    assert response.status_code == 422


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_missing_ticket_comments_return_not_found(
    client,
    ticket_url,
    method,
):
    response = client.request(
        method,
        "/api/v1/tickets/2147483647/comments",
        headers={"Origin": ORIGIN},
        json={"body": "Example reply."} if method == "POST" else None,
    )

    assert response.status_code == 404
