from hashlib import sha256

import pytest

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import KnowledgeChunk, KnowledgeDocument, KnowledgeDocumentRevision

from backend.knowledge_ingest import (
    MAX_DOCUMENT_BYTES,
    prepare_document,
    store_document,
)

def test_prepare_document_hashes_original_bytes():
    content = b"# Login\n\nReset your password.\n{* include.md *}\n"

    digest, chunks = prepare_document(content)

    assert digest == sha256(content).hexdigest()
    assert len(chunks) == 1
    assert chunks[0].text == "# Login Reset your password."
    assert (chunks[0].start_word, chunks[0].end_word) == (0, 5)


def test_prepare_document_overlaps_chunks_without_repeating_the_tail():
    words = [f"word{i}" for i in range(181)]

    _, chunks = prepare_document(" ".join(words).encode("utf-8"))

    assert [(chunk.start_word, chunk.end_word) for chunk in chunks] == [
        (0, 180),
        (140, 181),
    ]
    assert chunks[0].text.split()[-40:] == chunks[1].text.split()[:40]
    assert chunks[1].text.split()[-1] == "word180"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b" \n\t", "no searchable text"),
        (b"{* include.md *}\n/// note\n", "no searchable text"),
        (b"\xff", "must be UTF-8"),
        (b"x" * (MAX_DOCUMENT_BYTES + 1), "exceeds 1 MiB"),
    ],
)
def test_prepare_document_rejects_invalid_input(content, message):
    with pytest.raises(ValueError, match=message):
        prepare_document(content)


def test_store_document_skips_duplicates_and_preserves_revisions(
    db_connection,
    test_account,
):
    first_url = "https://docs.example.invalid/commit-a/login.md"
    second_url = "https://docs.example.invalid/commit-b/login.md"
    original = b"Reset your password from the login screen."
    updated = b"Reset your password from your account settings."

    identity = {
        "organisation_id": test_account["organisation_id"],
        "product_version": "v1",
        "source_key": "login.md",
        "title": "Login",
    }

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        assert store_document(db, **identity, source_url=first_url, content=original)
        assert not store_document(
            db, **identity, source_url=first_url, content=original
        )
        assert store_document(db, **identity, source_url=second_url, content=updated)

        document = db.scalars(
            select(KnowledgeDocument).where(
                KnowledgeDocument.organisation_id == identity["organisation_id"],
                KnowledgeDocument.product_version == identity["product_version"],
                KnowledgeDocument.source_key == identity["source_key"],
            )
        ).one()

        rows = db.execute(
            select(KnowledgeDocumentRevision.source_url, KnowledgeChunk.text)
            .join(
                KnowledgeChunk,
                KnowledgeChunk.revision_id == KnowledgeDocumentRevision.id,
            )
            .where(KnowledgeDocumentRevision.document_id == document.id)
            .order_by(KnowledgeDocumentRevision.id, KnowledgeChunk.ordinal)
        ).all()

        assert rows == [
            (first_url, original.decode("utf-8")),
            (second_url, updated.decode("utf-8")),
        ]
