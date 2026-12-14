import argparse
import json
from pathlib import Path

from sqlalchemy.orm import Session

from backend.database import engine
from backend.knowledge_ingest import MAX_DOCUMENT_BYTES, store_document
from backend.models import Organisation


def main() -> None:
    parser = argparse.ArgumentParser(description="Import a knowledge manifest")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--organisation-id", type=int, required=True)
    parser.add_argument("--product-version", required=True)
    args = parser.parse_args()

    manifest_path = args.manifest.resolve()
    root = manifest_path.parent
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    added = 0
    unchanged = 0

    with Session(engine) as db, db.begin():
        organisation = db.get(Organisation, args.organisation_id)
        if organisation is None or organisation.demo_expires_at is not None:
            parser.error("Select an existing permanent organisation")

        for source in manifest["sources"]:
            filename = source["file"]
            if Path(filename).suffix.lower() not in {".md", ".txt"}:
                continue

            path = (root / filename).resolve()
            if path.parent != root:
                raise ValueError(f"Document must sit beside the manifest: {filename}")

            with path.open("rb") as document:
                content = document.read(MAX_DOCUMENT_BYTES + 1)

            created = store_document(
                db,
                organisation_id=organisation.id,
                product_version=args.product_version,
                source_key=filename,
                title=source.get("title") or path.stem,
                source_url=source["source_url"],
                content=content,
            )
            if created:
                added += 1
            else:
                unchanged += 1

    print(f"New revisions: {added}")
    print(f"Unchanged documents: {unchanged}")


if __name__ == "__main__":
    main()
