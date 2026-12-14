from sqlalchemy.orm import Session

from backend.knowledge_ingest import store_document
from backend.knowledge_publish import publish_knowledge
from backend.knowledge_search import search_knowledge


def test_search_only_reads_the_current_publication_in_scope(
    db_connection,
    ticket_accounts,
):
    scope = {
        "organisation_id": ticket_accounts["owner"]["organisation_id"],
        "product_version": "v1",
    }
    source = {**scope, "source_key": "login.md", "title": "Login"}
    old_url = "https://docs.example.invalid/a/login.md"
    new_url = "https://docs.example.invalid/b/login.md"

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        assert store_document(
            db,
            **source,
            source_url=old_url,
            content=b"Reset your password from the login screen.",
        )
        assert search_knowledge(db, **scope, query="password") == []

        first = publish_knowledge(db, **scope)
        assert store_document(
            db,
            **source,
            source_url=new_url,
            content=b"Reset your password from your account settings.",
        )

        hits = search_knowledge(db, **scope, query="password")
        assert len(hits) == 1
        assert hits[0].publication_id == first.id
        assert hits[0].source_url == old_url
        old_revision_id = hits[0].revision_id

        second = publish_knowledge(db, **scope)
        hits = search_knowledge(db, **scope, query="password")
        assert len(hits) == 1
        assert hits[0].publication_id == second.id
        assert hits[0].revision_id != old_revision_id
        assert hits[0].source_url == new_url
        assert "account settings" in hits[0].passage

        assert (
            search_knowledge(
                db,
                organisation_id=scope["organisation_id"],
                product_version="v2",
                query="password",
            )
            == []
        )

        assert (
            search_knowledge(
                db,
                organisation_id=ticket_accounts["foreign_agent"]["organisation_id"],
                product_version="v1",
                query="password",
            )
            == []
        )
