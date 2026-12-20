import pytest
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Ticket, BackgroundJob, User, KnowledgeDocument, KnowledgeDocumentRevision
from backend.config import settings
from backend.knowledge_ingest import store_document
from backend.knowledge_publish import publish_knowledge
from backend.knowledge_search import published_chunks
from backend.retire_knowledge import retire_document
from backend import draft_jobs, job_dispatcher, classifier_jobs, knowledge_jobs

from pathlib import Path

TICKETS_URL = "/api/v1/tickets"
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


def make_ticket(client, title="Example issue"):
    response = client.post(
        TICKETS_URL,
        headers={"Origin": ORIGIN},
        json={"title": title, "description": "Details of the issue."},
    )
    assert response.status_code == 201
    return response.json()


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", TICKETS_URL),
        ("GET", f"{TICKETS_URL}/1"),
        ("POST", TICKETS_URL),
    ],
)
def test_ticket_endpoints_require_login(client, method, path):
    response = client.request(
        method,
        path,
        headers={"Origin": ORIGIN},
        json=(
            {"title": "Example", "description": "Details"} if method == "POST" else None
        ),
    )
    assert response.status_code == 401


def test_creation_persists_authenticated_ownership(client, test_account, db_connection):
    sign_in(client, test_account)
    ticket = make_ticket(client)

    assert ticket["created_by_id"] == test_account["id"]
    assert ticket["organisation_id"] == test_account["organisation_id"]
    assert ticket["status"] == "open"
    assert ticket["priority"] == "normal"
    assert ticket["assigned_to_id"] is None

    with Session(bind=db_connection) as session:
        stored = session.get(Ticket, ticket["id"])
        assert stored is not None
        assert stored.title == "Example issue"
        assert stored.created_by_id == test_account["id"]


def test_customer_can_retrieve_own_ticket(client, test_account):
    sign_in(client, test_account)
    ticket = make_ticket(client)

    response = client.get(f"{TICKETS_URL}/{ticket['id']}")

    assert response.status_code == 200
    assert response.json() == ticket


@pytest.mark.parametrize(
    "viewer",
    [
        "other_customer",
        "foreign_customer",
        "foreign_agent",
        "foreign_admin",
    ],
)
def test_unauthorised_accounts_cannot_read_or_list_ticket(
    client, ticket_accounts, viewer
):
    sign_in(client, ticket_accounts["owner"])
    ticket = make_ticket(client)

    sign_in(client, ticket_accounts[viewer])

    response = client.get(f"{TICKETS_URL}/{ticket['id']}")
    assert response.status_code == 404

    response = client.get(TICKETS_URL)
    assert response.status_code == 200
    assert ticket["id"] not in {item["id"] for item in response.json()}


@pytest.mark.parametrize("viewer", ["agent", "admin"])
def test_staff_can_access_only_their_organisations_tickets(
    client, ticket_accounts, viewer
):
    sign_in(client, ticket_accounts["owner"])
    first = make_ticket(client, "First customer's issue")

    sign_in(client, ticket_accounts["other_customer"])
    second = make_ticket(client, "Second customer's issue")

    sign_in(client, ticket_accounts["foreign_customer"])
    foreign = make_ticket(client, "Other organisation's issue")

    sign_in(client, ticket_accounts[viewer])

    response = client.get(TICKETS_URL)
    assert response.status_code == 200
    assert {item["id"] for item in response.json()} == {first["id"], second["id"]}

    for ticket in [first, second]:
        response = client.get(f"{TICKETS_URL}/{ticket['id']}")
        assert response.status_code == 200

    response = client.get(f"{TICKETS_URL}/{foreign['id']}")
    assert response.status_code == 404


@pytest.mark.parametrize(
    "field,value",
    [
        ("organisation_id", 999),
        ("created_by_id", 999),
        ("status", "resolved"),
    ],
)
def test_server_controlled_fields_are_rejected(
    client, test_account, db_connection, field, value
):
    sign_in(client, test_account)

    response = client.post(
        TICKETS_URL,
        headers={"Origin": ORIGIN},
        json={
            "title": "Example",
            "description": "Details",
            field: value,
        },
    )

    assert response.status_code == 422

    with Session(bind=db_connection) as session:
        assert session.scalar(select(Ticket.id).limit(1)) is None


@pytest.mark.parametrize(
    "payload",
    [
        {"title": "   ", "description": "Details"},
        {"title": "Example", "description": "\t\n"},
        {"title": "x" * 201, "description": "Details"},
        {"title": "Example", "description": "x" * 20001},
    ],
)
def test_invalid_ticket_text_is_rejected(client, test_account, payload):
    sign_in(client, test_account)

    response = client.post(
        TICKETS_URL,
        headers={"Origin": ORIGIN},
        json=payload,
    )

    assert response.status_code == 422


def test_listing_has_stable_pagination_and_validates_bounds(client, test_account):
    sign_in(client, test_account)
    tickets = [make_ticket(client, f"Issue {number}") for number in range(3)]
    expected_ids = [ticket["id"] for ticket in reversed(tickets)]

    first_page = client.get(TICKETS_URL, params={"limit": 2})
    second_page = client.get(
        TICKETS_URL,
        params={"limit": 2, "offset": 2},
    )

    assert first_page.status_code == 200
    assert second_page.status_code == 200

    received_ids = [item["id"] for item in first_page.json() + second_page.json()]
    assert received_ids == expected_ids

    assert client.get(TICKETS_URL, params={"limit": 101}).status_code == 422

    assert client.get(TICKETS_URL, params={"offset": -1}).status_code == 422


def test_ticket_filters_apply_before_pagination_and_keep_visibility(
    client,
    ticket_accounts,
    db_connection,
):
    owner = ticket_accounts["owner"]
    agent = ticket_accounts["agent"]

    sign_in(client, owner)
    target = make_ticket(client, "Original issue")
    wildcard_decoy = make_ticket(client, "ERRX42 issue")
    priority_decoy = make_ticket(client, "ERR_42 low priority")

    sign_in(client, ticket_accounts["other_customer"])
    colleague = make_ticket(client, "ERR_42 colleague issue")

    sign_in(client, ticket_accounts["foreign_customer"])
    foreign = make_ticket(client, "ERR_42 foreign issue")

    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as db:
        for ticket in (target, wildcard_decoy, priority_decoy, colleague, foreign):
            row = db.get(Ticket, ticket["id"])
            row.status = "in_progress"
            row.priority = "low" if ticket == priority_decoy else "high"
            row.category = "bug"
            if ticket != foreign:
                row.assigned_to_id = agent["id"]
        db.get(Ticket, target["id"]).description = "Export failed with ERR_42."
        db.commit()

    filters = {
        "q": "err_42",
        "status": "in_progress",
        "priority": "high",
        "category": "bug",
    }

    sign_in(client, agent)
    filtered = client.get(TICKETS_URL, params=filters).raise_for_status().json()
    assert {row["id"] for row in filtered} == {target["id"], colleague["id"]}

    assigned = {**filters, "assigned_to_id": agent["id"], "limit": 1}
    first_page = client.get(TICKETS_URL, params=assigned).raise_for_status().json()
    second_page = (
        client.get(TICKETS_URL, params={**assigned, "offset": 1})
        .raise_for_status()
        .json()
    )
    assert [row["id"] for row in first_page + second_page] == [
        colleague["id"],
        target["id"],
    ]

    other_assignee = {**filters, "assigned_to_id": ticket_accounts["admin"]["id"]}
    assert client.get(
        TICKETS_URL, params=other_assignee
    ).raise_for_status().json() == []

    sign_in(client, owner)
    own = client.get(TICKETS_URL, params=filters).raise_for_status().json()
    assert [row["id"] for row in own] == [target["id"]]
    assert client.get(TICKETS_URL, params={"status": "invalid"}).status_code == 422


@pytest.mark.parametrize("origin", [None, "https://attacker.example"])
def test_ticket_creation_requires_trusted_origin(client, test_account, origin):
    sign_in(client, test_account)
    headers = {} if origin is None else {"Origin": origin}

    response = client.post(
        TICKETS_URL,
        headers=headers,
        json={"title": "Example", "description": "Details"},
    )

    assert response.status_code == 403
    assert client.get(TICKETS_URL).json() == []


def test_category_suggestion_is_staff_only_and_read_only(
    client,
    ticket_accounts,
    monkeypatch,
):
    sign_in(client, ticket_accounts["owner"])
    ticket = make_ticket(client)
    url = f"{TICKETS_URL}/{ticket['id']}/category-suggestion"
    headers = {"Origin": ORIGIN}
    model_path = Path("test-classifier.joblib")
    calls = []

    def fake_suggestion(path, title, description):
        calls.append((path, title, description))
        return "bug", "test-v1"

    monkeypatch.setattr(settings, "classifier_model_path", model_path)
    monkeypatch.setattr("backend.tickets.suggest_category", fake_suggestion)

    assert client.post(url, headers=headers).status_code == 403

    sign_in(client, ticket_accounts["foreign_agent"])
    assert client.post(url, headers=headers).status_code == 404
    assert calls == []

    sign_in(client, ticket_accounts["agent"])
    response = client.post(url, headers=headers)
    assert response.status_code == 200
    assert response.json() == {"category": "bug", "model_version": "test-v1"}
    assert calls == [(model_path, ticket["title"], ticket["description"])]
    assert client.get(f"{TICKETS_URL}/{ticket['id']}").json() == ticket

    monkeypatch.setattr(settings, "classifier_model_path", None)
    assert client.post(url, headers=headers).status_code == 503
    assert len(calls) == 1


def test_ticket_knowledge_search_returns_citations_only_to_staff(
    client,
    ticket_accounts,
    db_connection,
):
    owner = ticket_accounts["owner"]
    scope = {"organisation_id": owner["organisation_id"], "product_version": "v1"}
    citation = "https://docs.example.invalid/handling-errors.md"

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        assert store_document(
            db,
            **scope,
            source_key="handling-errors.md",
            title="Handling errors",
            source_url=citation,
            content=b"Use HTTPException to return an HTTP error.",
        )
        publication_id = publish_knowledge(db, **scope).id
        db.commit()

    sign_in(client, owner)
    ticket = make_ticket(client)
    url = f"{TICKETS_URL}/{ticket['id']}/knowledge-search"
    headers = {"Origin": ORIGIN}
    query = {"query": "HTTPException", "product_version": "v1"}

    assert client.post(url, headers=headers, json=query).status_code == 403

    sign_in(client, ticket_accounts["foreign_agent"])
    assert client.post(url, headers=headers, json=query).status_code == 404

    sign_in(client, ticket_accounts["agent"])
    response = client.post(url, headers=headers, json=query)
    assert response.status_code == 200
    hits = response.json()
    assert len(hits) == 1
    assert hits[0]["publication_id"] == publication_id
    assert hits[0]["source_url"] == citation
    assert "HTTPException" in hits[0]["passage"]

    wrong_version = client.post(
        url,
        headers=headers,
        json={**query, "product_version": "v2"},
    )
    assert wrong_version.status_code == 200
    assert wrong_version.json() == []
    revised_citation = "https://docs.example.invalid/revised/handling-errors.md"

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db, db.begin():
        assert store_document(
            db,
            **scope,
            source_key="handling-errors.md",
            title="Handling errors",
            source_url=revised_citation,
            content=b"Raise HTTPException with status code 404 for a missing item.",
        )

    def current_hit():
        result = client.post(url, headers=headers, json=query)
        assert result.status_code == 200
        (hit,) = result.json()
        return hit

    assert current_hit()["source_url"] == citation

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        with pytest.raises(RuntimeError, match="Simulated publication failure"):
            with db.begin():
                publish_knowledge(db, **scope)
                raise RuntimeError("Simulated publication failure")

    assert current_hit()["source_url"] == citation

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db, db.begin():
        revised_publication_id = publish_knowledge(db, **scope).id

    revised_hit = current_hit()
    assert revised_hit["publication_id"] == revised_publication_id
    assert revised_hit["revision_id"] != hits[0]["revision_id"]
    assert revised_hit["source_url"] == revised_citation
    assert "404 for a missing item" in revised_hit["passage"]


def test_ticket_reply_draft_uses_published_evidence_without_posting(
    client,
    ticket_accounts,
    db_connection,
    monkeypatch,
):
    owner = ticket_accounts["owner"]
    scope = {"organisation_id": owner["organisation_id"], "product_version": "v1"}
    citation = "https://docs.example.invalid/handling-errors.md"

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        assert store_document(
            db,
            **scope,
            source_key="handling-errors.md",
            title="Handling errors",
            source_url=citation,
            content=b"Raise HTTPException to return an HTTP error.",
        )
        publish_knowledge(db, **scope)
        db.commit()

    sign_in(client, owner)
    ticket = make_ticket(client, title="How do I return an HTTP error?")
    ticket_url = f"{TICKETS_URL}/{ticket['id']}"
    draft_url = f"{ticket_url}/reply-draft"
    headers = {"Origin": ORIGIN}
    query = {"query": "HTTPException", "product_version": "v1"}

    assert client.post(draft_url, headers=headers, json=query).status_code == 403

    sign_in(client, ticket_accounts["foreign_agent"])
    assert client.post(draft_url, headers=headers, json=query).status_code == 404

    sign_in(client, ticket_accounts["agent"])
    before_comments = client.get(f"{ticket_url}/comments")
    assert before_comments.status_code == 200
    assert client.post(draft_url, headers=headers, json=query).status_code == 503

    prompts = []

    def controlled_response(prompt):
        prompts.append(prompt)
        inputs = json.loads(prompt.split("\n\n", 1)[1])
        assert inputs["ticket"]["title"] == ticket["title"]
        passage = inputs["passages"][0]
        assert "HTTPException" in passage["text"]
        return json.dumps(
            {
                "status": "draft",
                "draft": "Raise HTTPException to return an HTTP error.",
                "source_ids": [passage["id"]],
            }
        )

    monkeypatch.setattr("backend.tickets.generate_draft_text", controlled_response)

    response = client.post(draft_url, headers=headers, json=query)
    assert response.status_code == 200
    draft = response.json()
    assert draft["status"] == "draft"
    assert draft["citations"][0]["source_url"] == citation

    empty = client.post(
        draft_url,
        headers=headers,
        json={**query, "product_version": "v2"},
    )
    assert empty.status_code == 200
    assert empty.json() == {
        "status": "insufficient_evidence",
        "text": None,
        "citations": [],
    }
    assert len(prompts) == 1

    assert client.get(ticket_url).json() == ticket
    assert client.get(f"{ticket_url}/comments").json() == before_comments.json()


def test_retired_knowledge_is_excluded_from_search_and_drafts(
    client,
    ticket_accounts,
    db_connection,
    monkeypatch,
):
    scope = {
        "organisation_id": ticket_accounts["owner"]["organisation_id"],
        "product_version": "v1",
    }
    removed_url = "https://docs.example.invalid/legacy.md"
    active_url = "https://docs.example.invalid/billing.md"

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db, db.begin():
        for key, url, content in (
            ("legacy.md", removed_url, b"Legacy export instructions."),
            ("billing.md", active_url, b"Billing invoices are available in settings."),
        ):
            assert store_document(
                db,
                **scope,
                source_key=key,
                title=key,
                source_url=url,
                content=content,
            )
        publication_id = publish_knowledge(db, **scope).id

    sign_in(client, ticket_accounts["owner"])
    ticket = make_ticket(client)
    sign_in(client, ticket_accounts["agent"])
    base = f"{TICKETS_URL}/{ticket['id']}"
    headers = {"Origin": ORIGIN}

    def search(query):
        response = client.post(
            f"{base}/knowledge-search",
            headers=headers,
            json={"query": query, "product_version": "v1"},
        )
        assert response.status_code == 200
        return response.json()

    assert [hit["source_url"] for hit in search("legacy")] == [removed_url]

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db, db.begin():
        assert retire_document(db, **scope, source_key="legacy.md")
        assert not retire_document(db, **scope, source_key="legacy.md")
        assert [hit.source_url for hit in published_chunks(db, **scope)] == [active_url]

    assert search("legacy") == []
    (active_hit,) = search("billing")
    assert active_hit["source_url"] == active_url
    assert active_hit["publication_id"] == publication_id

    def unexpected_generation(*args, **kwargs):
        pytest.fail("Draft generation ran without eligible evidence")

    monkeypatch.setattr("backend.tickets.generate_draft_text", unexpected_generation)
    draft = client.post(
        f"{base}/reply-draft",
        headers=headers,
        json={"query": "legacy", "product_version": "v1"},
    )
    assert draft.status_code == 200
    assert draft.json()["status"] == "insufficient_evidence"
    assert draft.json()["citations"] == []


def test_staff_can_queue_distinct_reply_drafts_for_the_same_ticket_version(
    client,
    ticket_accounts,
    db_connection,
    monkeypatch,
):
    owner = ticket_accounts["owner"]
    agent = ticket_accounts["agent"]
    sign_in(client, owner)
    ticket = make_ticket(client)
    url = f"{TICKETS_URL}/{ticket['id']}/reply-draft/jobs"
    headers = {"Origin": ORIGIN}
    request = {"query": "HTTPException", "product_version": "v1"}

    monkeypatch.setattr(settings, "draft_jobs_enabled", False)
    sign_in(client, agent)
    assert client.post(url, headers=headers, json=request).status_code == 404

    monkeypatch.setattr(settings, "draft_jobs_enabled", True)
    sign_in(client, owner)
    assert client.post(url, headers=headers, json=request).status_code == 403

    sign_in(client, ticket_accounts["foreign_agent"])
    assert client.post(url, headers=headers, json=request).status_code == 404

    def unexpected_generation(*args, **kwargs):
        pytest.fail("Queueing a draft called the model")

    monkeypatch.setattr("backend.tickets.generate_draft_text", unexpected_generation)
    sign_in(client, agent)

    job_ids = []
    for query in ("HTTPException", "missing item"):
        response = client.post(url, headers=headers, json={**request, "query": query})
        assert response.status_code == 202
        job = response.json()
        assert job["state"] == "queued"
        assert job["attempts"] == 0
        job_ids.append(job["id"])

    assert len(set(job_ids)) == 2
    with Session(bind=db_connection) as db:
        jobs = [db.get(BackgroundJob, job_id) for job_id in job_ids]
        assert [job.payload["query"] for job in jobs] == [
            "HTTPException",
            "missing item",
        ]
        for job in jobs:
            assert job.ticket_id == ticket["id"]
            assert job.ticket_version == ticket["version"]
            assert job.organisation_id == owner["organisation_id"]
            assert job.requested_by_id == agent["id"]
            assert job.kind == "ticket.reply_draft"
            assert job.result is None


@pytest.mark.parametrize("revoke_staff_access", [False, True])
def test_draft_worker_routes_and_rechecks_access(
    client,
    ticket_accounts,
    db_connection,
    monkeypatch,
    revoke_staff_access,
):
    monkeypatch.setattr(settings, "draft_jobs_enabled", True)
    agent = ticket_accounts["agent"]
    scope = {
        "organisation_id": agent["organisation_id"],
        "product_version": "v1",
    }

    def make_session():
        return Session(
            bind=db_connection,
            join_transaction_mode="create_savepoint",
        )

    with make_session() as db, db.begin():
        assert store_document(
            db,
            **scope,
            source_key="errors.md",
            title="Handling errors",
            source_url="https://docs.example.invalid/errors.md",
            content=b"Raise HTTPException with status code 404 for a missing item.",
        )
        publish_knowledge(db, **scope)
        (hit,) = published_chunks(db, **scope)

    sign_in(client, ticket_accounts["owner"])
    ticket = make_ticket(client)
    sign_in(client, agent)
    response = client.post(
        f"{TICKETS_URL}/{ticket['id']}/reply-draft/jobs",
        headers={"Origin": ORIGIN},
        json={"query": "HTTPException", "product_version": "v1"},
    )
    assert response.status_code == 202
    job_id = response.json()["id"]

    published = []
    monkeypatch.setattr(
        job_dispatcher.celery_app,
        "send_task",
        lambda task, **options: published.append((task, options)),
    )
    with make_session() as db:
        assert job_dispatcher.dispatch_one(db) == job_id

    assert published == [
        (
            "supportdesk.generate_reply_draft",
            {"args": [job_id], "queue": "supportdesk.ai", "retry": False},
        )
    ]

    if revoke_staff_access:
        with make_session() as db, db.begin():
            db.get(User, agent["id"]).role = "customer"

    model_calls = []

    def generate(prompt):
        model_calls.append(prompt)
        return json.dumps(
            {
                "status": "draft",
                "draft": "Raise HTTPException with a 404 status code.",
                "source_ids": [hit.chunk_id],
            }
        )

    monkeypatch.setattr(draft_jobs, "Session", lambda _engine: make_session())
    monkeypatch.setattr(draft_jobs, "generate_draft_text", generate)
    draft_jobs.generate_reply_draft_job.run(job_id)

    with make_session() as db:
        job = db.get(BackgroundJob, job_id)
        assert job.attempts == 1
        if revoke_staff_access:
            assert model_calls == []
            assert job.state == "failed"
            assert job.error_code == "draft_request_unavailable"
            assert job.result is None
        else:
            assert len(model_calls) == 1
            assert job.state == "succeeded"
            assert job.result == {
                "status": "draft",
                "text": "Raise HTTPException with a 404 status code.",
                "source_ids": [hit.chunk_id],
                "context_ids": [hit.chunk_id],
            }


def test_draft_result_is_hidden_when_uncited_context_is_retired(
    client,
    ticket_accounts,
    db_connection,
    monkeypatch,
):
    monkeypatch.setattr(settings, "draft_jobs_enabled", True)
    agent = ticket_accounts["agent"]
    scope = {
        "organisation_id": agent["organisation_id"],
        "product_version": "v1",
    }

    sign_in(client, ticket_accounts["owner"])
    ticket = make_ticket(client)

    def make_session():
        return Session(
            bind=db_connection,
            join_transaction_mode="create_savepoint",
        )

    with make_session() as db, db.begin():
        for key, content in (
            ("current.md", b"Use HTTPException for a missing item."),
            ("legacy.md", b"Legacy guidance used an older error format."),
        ):
            assert store_document(
                db,
                **scope,
                source_key=key,
                title=key,
                source_url=f"https://docs.example.invalid/{key}",
                content=content,
            )
        publish_knowledge(db, **scope)
        chunks = {hit.title: hit.chunk_id for hit in published_chunks(db, **scope)}

        job = BackgroundJob(
            organisation_id=scope["organisation_id"],
            ticket_id=ticket["id"],
            ticket_version=ticket["version"],
            kind="ticket.reply_draft",
            requested_by_id=agent["id"],
            payload={"product_version": "v1", "query": "HTTPException", "limit": 5},
        )
        db.add(job)
        db.flush()
        job_id = job.id

    url = f"/api/v1/jobs/{job_id}/reply-draft"
    sign_in(client, ticket_accounts["owner"])
    assert client.get(url).status_code == 403

    sign_in(client, ticket_accounts["foreign_agent"])
    assert client.get(url).status_code == 404

    sign_in(client, agent)
    assert client.get(url).status_code == 409

    with make_session() as db, db.begin():
        job = db.get(BackgroundJob, job_id)
        job.state = "succeeded"
        job.result = {
            "status": "draft",
            "text": "Raise HTTPException when the item is missing.",
            "source_ids": [chunks["current.md"]],
            "context_ids": [chunks["current.md"], chunks["legacy.md"]],
        }

    response = client.get(url)
    assert response.status_code == 200
    assert response.json()["text"] == "Raise HTTPException when the item is missing."
    assert [hit["chunk_id"] for hit in response.json()["citations"]] == [
        chunks["current.md"],
    ]

    with make_session() as db, db.begin():
        assert retire_document(db, **scope, source_key="legacy.md")
        assert [hit.chunk_id for hit in published_chunks(db, **scope)] == [
            chunks["current.md"],
        ]

    response = client.get(url)
    assert response.status_code == 409
    assert response.json() == {
        "detail": "Draft evidence changed. Generate a new draft."
    }


def test_staff_can_queue_classification_without_changing_the_ticket(
    client,
    ticket_accounts,
    db_connection,
    monkeypatch,
):
    owner = ticket_accounts["owner"]
    agent = ticket_accounts["agent"]
    sign_in(client, owner)
    ticket = make_ticket(client)
    url = f"{TICKETS_URL}/{ticket['id']}/category-suggestion/jobs"
    headers = {"Origin": ORIGIN}

    monkeypatch.setattr(settings, "classifier_jobs_enabled", False)
    sign_in(client, agent)
    assert client.post(url, headers=headers).status_code == 404

    monkeypatch.setattr(settings, "classifier_jobs_enabled", True)
    sign_in(client, owner)
    assert client.post(url, headers=headers).status_code == 403

    sign_in(client, ticket_accounts["foreign_agent"])
    assert client.post(url, headers=headers).status_code == 404

    def unexpected_inference(*args, **kwargs):
        pytest.fail("Queueing classification ran inference")

    monkeypatch.setattr("backend.tickets.suggest_category", unexpected_inference)
    sign_in(client, agent)
    response = client.post(url, headers=headers)
    assert response.status_code == 202
    assert response.json()["state"] == "queued"

    with Session(bind=db_connection) as db:
        job = db.get(BackgroundJob, response.json()["id"])
        assert job.kind == "ticket.classify"
        assert job.requested_by_id == agent["id"]
        assert job.organisation_id == owner["organisation_id"]
        assert job.ticket_id == ticket["id"]
        assert job.ticket_version == ticket["version"]
        assert job.result is None

        stored = db.get(Ticket, ticket["id"])
        assert stored.category == ticket["category"]
        assert stored.version == ticket["version"]


def test_classifier_worker_stores_suggestion_without_updating_ticket(
    client,
    ticket_accounts,
    db_connection,
    monkeypatch,
):
    monkeypatch.setattr(settings, "classifier_jobs_enabled", True)
    monkeypatch.setattr(
        settings, "classifier_model_path", Path("test-classifier.joblib")
    )

    def make_session():
        return Session(
            bind=db_connection,
            join_transaction_mode="create_savepoint",
        )

    sign_in(client, ticket_accounts["owner"])
    ticket = make_ticket(client)
    sign_in(client, ticket_accounts["agent"])
    response = client.post(
        f"{TICKETS_URL}/{ticket['id']}/category-suggestion/jobs",
        headers={"Origin": ORIGIN},
    )
    assert response.status_code == 202
    job_id = response.json()["id"]

    published = []
    monkeypatch.setattr(
        job_dispatcher.celery_app,
        "send_task",
        lambda task, **options: published.append((task, options)),
    )
    with make_session() as db:
        assert job_dispatcher.dispatch_one(db) == job_id
    assert published == [
        (
            "supportdesk.classify_ticket",
            {"args": [job_id], "queue": "supportdesk.ai", "retry": False},
        )
    ]

    monkeypatch.setattr(classifier_jobs, "Session", lambda _engine: make_session())
    monkeypatch.setattr(
        classifier_jobs,
        "suggest_category",
        lambda path, title, description: ("bug", "test-model-v1"),
    )
    classifier_jobs.classify_ticket_job.run(job_id)

    with make_session() as db:
        job = db.get(BackgroundJob, job_id)
        assert job.state == "succeeded"
        assert job.attempts == 1
        assert job.result == {"category": "bug", "model_version": "test-model-v1"}

        stored = db.get(Ticket, ticket["id"])
        assert stored.category == ticket["category"]
        assert stored.version == ticket["version"]
    result_url = f"/api/v1/jobs/{job_id}/category-suggestion"
    response = client.get(result_url)
    assert response.status_code == 200
    assert response.json() == {
        "category": "bug", "model_version": "test-model-v1", "job_id": job_id,
    }

    sign_in(client, ticket_accounts["foreign_agent"])
    assert client.get(result_url).status_code == 404

    sign_in(client, ticket_accounts["agent"])
    updated = client.patch(
        f"{TICKETS_URL}/{ticket['id']}",
        headers={"Origin": ORIGIN},
        json={"version": ticket["version"], "priority": "high"},
    )
    assert updated.status_code == 200
    assert client.get(result_url).status_code == 409


def test_document_import_jobs_require_admin_and_stage_only_the_request(
    client,
    ticket_accounts,
    db_connection,
    monkeypatch,
):
    url = "/api/v1/knowledge/import/jobs"
    headers = {"Origin": ORIGIN}
    request = {
        "product_version": "queued-test-v1",
        "source_key": "errors.md",
        "title": "Handling errors",
        "source_url": "https://docs.example.invalid/errors.md",
        "content": "Raise HTTPException when an item is missing.",
    }

    monkeypatch.setattr(settings, "document_jobs_enabled", False)
    admin = ticket_accounts["admin"]
    sign_in(client, admin)
    assert client.post(url, headers=headers, json=request).status_code == 404

    monkeypatch.setattr(settings, "document_jobs_enabled", True)
    sign_in(client, ticket_accounts["agent"])
    assert client.post(url, headers=headers, json=request).status_code == 403

    sign_in(client, admin)
    invalid = {**request, "content": "text\x00with a null character"}
    assert client.post(url, headers=headers, json=invalid).status_code == 422

    response = client.post(url, headers=headers, json=request)
    assert response.status_code == 202
    assert response.json()["ticket_id"] is None
    assert response.json()["state"] == "queued"

    with Session(bind=db_connection) as db:
        job = db.get(BackgroundJob, response.json()["id"])
        assert job.kind == "knowledge.ingest"
        assert job.organisation_id == admin["organisation_id"]
        assert job.requested_by_id == admin["id"]
        assert job.ticket_id is None and job.ticket_version is None
        assert job.payload == request
        assert job.result is None
        assert (
            db.scalar(
                select(KnowledgeDocument.id).where(
                    KnowledgeDocument.organisation_id == admin["organisation_id"],
                    KnowledgeDocument.product_version == request["product_version"],
                )
            )
            is None
        )


def test_document_worker_stages_one_revision_until_publication(
    client,
    ticket_accounts,
    db_connection,
    monkeypatch,
):
    monkeypatch.setattr(settings, "document_jobs_enabled", True)
    admin = ticket_accounts["admin"]
    scope = {
        "organisation_id": admin["organisation_id"],
        "product_version": "worker-test-v1",
    }
    source_url = "https://docs.example.invalid/errors.md"
    request = {
        "product_version": scope["product_version"],
        "source_key": "errors.md",
        "title": "Handling errors",
        "source_url": source_url,
        "content": "Raise HTTPException when an item is missing.",
    }

    def make_session():
        return Session(
            bind=db_connection,
            join_transaction_mode="create_savepoint",
        )

    published = []
    monkeypatch.setattr(
        job_dispatcher.celery_app,
        "send_task",
        lambda task, **options: published.append((task, options)),
    )
    monkeypatch.setattr(knowledge_jobs, "Session", lambda _engine: make_session())
    sign_in(client, admin)

    for expected_new_revision in (True, False):
        response = client.post(
            "/api/v1/knowledge/import/jobs",
            headers={"Origin": ORIGIN},
            json=request,
        )
        assert response.status_code == 202
        job_id = response.json()["id"]

        with make_session() as db:
            assert job_dispatcher.dispatch_one(db) == job_id
        assert published[-1] == (
            "supportdesk.ingest_knowledge_document",
            {"args": [job_id], "queue": "supportdesk.documents", "retry": False},
        )

        knowledge_jobs.ingest_knowledge_document_job.run(job_id)

        with make_session() as db:
            job = db.get(BackgroundJob, job_id)
            assert job.state == "succeeded"
            assert job.attempts == 1
            assert job.result == {"new_revision": expected_new_revision}
            assert "content" not in job.payload
            assert published_chunks(db, **scope) == []

    with make_session() as db, db.begin():
        revisions = db.scalars(
            select(KnowledgeDocumentRevision.id)
            .join(KnowledgeDocument)
            .where(
                KnowledgeDocument.organisation_id == scope["organisation_id"],
                KnowledgeDocument.product_version == scope["product_version"],
            )
        ).all()
        assert len(revisions) == 1

    publish_url = "/api/v1/knowledge/publications"
    body = {"product_version": request["product_version"]}
    headers = {"Origin": ORIGIN}

    sign_in(client, ticket_accounts["agent"])
    assert client.post(publish_url, headers=headers, json=body).status_code == 403

    sign_in(client, ticket_accounts["foreign_admin"])
    assert client.post(publish_url, headers=headers, json=body).status_code == 409

    sign_in(client, admin)
    response = client.post(publish_url, headers=headers, json=body)
    assert response.status_code == 201
    publication_id = response.json()["publication_id"]

    with make_session() as db:
        (hit,) = published_chunks(db, **scope)
        assert hit.publication_id == publication_id
        assert hit.source_url == source_url
        assert "HTTPException" in hit.passage


def test_organisation_ticket_assignees_are_staff_only_and_scoped(
    client, ticket_accounts
):
    url = f"{TICKETS_URL}/assignees"

    sign_in(client, ticket_accounts["owner"])
    assert client.get(url).status_code == 403

    sign_in(client, ticket_accounts["admin"])
    assert client.get(url).raise_for_status().json() == [
        {
            "id": ticket_accounts["agent"]["id"],
            "email": ticket_accounts["agent"]["email"],
        }
    ]

    sign_in(client, ticket_accounts["foreign_agent"])
    assert client.get(url).raise_for_status().json() == [
        {
            "id": ticket_accounts["foreign_agent"]["id"],
            "email": ticket_accounts["foreign_agent"]["email"],
        }
    ]


def test_admin_retires_only_own_knowledge_source_and_search_excludes_it(
    client, ticket_accounts, db_connection, monkeypatch
):
    monkeypatch.setattr(settings, "document_jobs_enabled", True)
    version = "retirement-test-v1"
    retirement = {"product_version": version, "source_key": "errors.md"}
    headers = {"Origin": ORIGIN}
    query = {"product_version": version, "query": "HTTPException"}

    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as db:
        for account, source in (
            ("admin", "https://docs.example.invalid/own/errors.md"),
            ("foreign_admin", "https://docs.example.invalid/foreign/errors.md"),
        ):
            scope = {
                "organisation_id": ticket_accounts[account]["organisation_id"],
                "product_version": version,
            }
            assert store_document(
                db,
                **scope,
                source_key="errors.md",
                title="Handling errors",
                source_url=source,
                content=b"Raise HTTPException when an item is missing.",
            )
            publish_knowledge(db, **scope)
        db.commit()

    sign_in(client, ticket_accounts["owner"])
    own_ticket = make_ticket(client)
    sign_in(client, ticket_accounts["foreign_customer"])
    foreign_ticket = make_ticket(client)

    retire_url = "/api/v1/knowledge/documents/retire"
    own_search = f"{TICKETS_URL}/{own_ticket['id']}/knowledge-search"
    foreign_search = f"{TICKETS_URL}/{foreign_ticket['id']}/knowledge-search"

    sign_in(client, ticket_accounts["agent"])
    assert client.post(retire_url, headers=headers, json=retirement).status_code == 403
    before = client.post(own_search, headers=headers, json=query)
    assert before.status_code == 200
    assert [hit["source_url"] for hit in before.json()] == [
        "https://docs.example.invalid/own/errors.md"
    ]

    sign_in(client, ticket_accounts["admin"])
    assert client.post(retire_url, headers=headers, json=retirement).status_code == 204
    assert client.post(retire_url, headers=headers, json=retirement).status_code == 404

    sign_in(client, ticket_accounts["agent"])
    after = client.post(own_search, headers=headers, json=query)
    assert after.status_code == 200
    assert after.json() == []

    sign_in(client, ticket_accounts["foreign_agent"])
    foreign = client.post(foreign_search, headers=headers, json=query)
    assert foreign.status_code == 200
    assert [hit["source_url"] for hit in foreign.json()] == [
        "https://docs.example.invalid/foreign/errors.md"
    ]
