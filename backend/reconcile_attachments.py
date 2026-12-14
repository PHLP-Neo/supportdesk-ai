from sqlalchemy import select

from backend.database import engine
from backend.models import Attachment
from backend.storage import StorageSettings, create_storage_client


def main():
    settings = StorageSettings()
    client = create_storage_client(settings)

    with engine.connect() as connection:
        database_keys = set(connection.execute(select(Attachment.object_key)).scalars())

    storage_keys = set()

    paginator = client.get_paginator("list_objects_v2")

    for page in paginator.paginate(
        Bucket=settings.storage_bucket,
        Prefix="organisations/",
    ):
        for item in page.get("Contents", []):
            storage_keys.add(item["Key"])

    orphaned = storage_keys - database_keys
    missing = database_keys - storage_keys

    print("Database records:", len(database_keys))
    print("Stored objects:", len(storage_keys))
    print("Orphan candidates:", len(orphaned))
    print("Missing object candidates:", len(missing))

    for key in sorted(orphaned):
        print("ORPHAN:", key)

    for key in sorted(missing):
        print("MISSING:", key)


if __name__ == "__main__":
    main()
