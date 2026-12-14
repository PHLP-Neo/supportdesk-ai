import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.knowledge_ingest import store_document
from backend.knowledge_publish import publish_knowledge
from backend.models import KnowledgePublication, KnowledgePublicationDocument


def test_publication_pins_revisions_and_rolls_back_failed_switch(
    db_connection,
    test_account,
):
    scope = {
        "organisation_id": test_account["organisation_id"],
        "product_version": "v1",
    }
    source = {
        **scope,
        "source_key": "login.md",
        "title": "Login",
        "source_url": "https://docs.example.invalid/login.md",
    }

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        assert store_document(db, **source, content=b"Original login instructions.")
        first = publish_knowledge(db, **scope)
        first_id = first.id
        db.commit()

        assert store_document(db, **source, content=b"Updated login instructions.")
        db.commit()

        with pytest.raises(RuntimeError, match="Simulated publish failure"):
            with db.begin():
                publish_knowledge(db, **scope)
                raise RuntimeError("Simulated publish failure")

        current = select(KnowledgePublication.id).where(
            KnowledgePublication.organisation_id == scope["organisation_id"],
            KnowledgePublication.product_version == scope["product_version"],
            KnowledgePublication.is_current.is_(True),
        )
        assert db.execute(current).scalar_one() == first_id

        second = publish_knowledge(db, **scope)
        assert db.execute(current).scalar_one() == second.id

        def pinned_revision(publication_id: int) -> int:
            return db.execute(
                select(KnowledgePublicationDocument.revision_id).where(
                    KnowledgePublicationDocument.publication_id == publication_id,
                )
            ).scalar_one()

        assert pinned_revision(first_id) < pinned_revision(second.id)
