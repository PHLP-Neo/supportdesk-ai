import argparse

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from backend.database import engine
from backend.models import KnowledgeDocument, Organisation


def retire_document(
    db: Session,
    *,
    organisation_id: int,
    product_version: str,
    source_key: str,
) -> bool:
    organisation = db.get(Organisation, organisation_id, with_for_update=True)
    if organisation is None or organisation.demo_expires_at is not None:
        return False

    retired_id = db.scalar(
        update(KnowledgeDocument)
        .where(
            KnowledgeDocument.organisation_id == organisation_id,
            KnowledgeDocument.product_version == product_version,
            KnowledgeDocument.source_key == source_key,
            KnowledgeDocument.retired_at.is_(None),
        )
        .values(retired_at=func.now())
        .returning(KnowledgeDocument.id)
    )
    return retired_id is not None


def main() -> None:
    parser = argparse.ArgumentParser(description="Retire a published knowledge source")
    parser.add_argument("--organisation-id", type=int, required=True)
    parser.add_argument("--product-version", required=True)
    parser.add_argument("--source-key", required=True)
    args = parser.parse_args()

    with Session(engine) as db, db.begin():
        retired = retire_document(db, **vars(args))

    print("Source retired." if retired else "No active source matched.")


if __name__ == "__main__":
    main()
