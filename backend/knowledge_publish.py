import argparse

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend.database import engine
from backend.models import (
    KnowledgeDocument,
    KnowledgeDocumentRevision,
    KnowledgePublication,
    KnowledgePublicationDocument,
    Organisation,
)


def publish_knowledge(
    db: Session,
    *,
    organisation_id: int,
    product_version: str,
) -> KnowledgePublication:
    organisation = db.get(Organisation, organisation_id, with_for_update=True)
    if organisation is None or organisation.demo_expires_at is not None:
        raise ValueError("Select an existing permanent organisation")

    revisions = db.execute(
        select(KnowledgeDocument.id, func.max(KnowledgeDocumentRevision.id))
        .join(
            KnowledgeDocumentRevision,
            KnowledgeDocumentRevision.document_id == KnowledgeDocument.id,
        )
        .where(
            KnowledgeDocument.organisation_id == organisation_id,
            KnowledgeDocument.product_version == product_version,
            KnowledgeDocument.retired_at.is_(None),
        )
        .group_by(KnowledgeDocument.id)
    ).all()

    if not revisions:
        raise ValueError("No imported documents for this product version")

    publication = KnowledgePublication(
        organisation_id=organisation_id,
        product_version=product_version,
        is_current=False,
    )
    db.add(publication)
    db.flush()

    db.add_all(
        [
            KnowledgePublicationDocument(
                publication_id=publication.id,
                document_id=document_id,
                organisation_id=organisation_id,
                product_version=product_version,
                revision_id=revision_id,
            )
            for document_id, revision_id in revisions
        ]
    )
    db.flush()

    db.execute(
        update(KnowledgePublication)
        .where(
            KnowledgePublication.organisation_id == organisation_id,
            KnowledgePublication.product_version == product_version,
            KnowledgePublication.is_current.is_(True),
        )
        .values(is_current=False)
    )
    publication.is_current = True
    db.flush()
    return publication


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish imported knowledge documents")
    parser.add_argument("--organisation-id", type=int, required=True)
    parser.add_argument("--product-version", required=True)
    args = parser.parse_args()

    try:
        with Session(engine) as db, db.begin():
            publication = publish_knowledge(
                db,
                organisation_id=args.organisation_id,
                product_version=args.product_version,
            )
            publication_id = publication.id
    except ValueError as exc:
        parser.error(str(exc))

    print(f"Published snapshot {publication_id}")


if __name__ == "__main__":
    main()
