import hashlib
from uuid import uuid4

from botocore.exceptions import ClientError

from backend.storage import StorageSettings, create_storage_client


def main():
    settings = StorageSettings()
    client = create_storage_client(settings)

    bucket = settings.storage_bucket
    object_key = f"storage-checks/{uuid4()}.txt"

    content = b"SupportDesk AI storage round-trip test."

    original_hash = hashlib.sha256(content).hexdigest()

    print("Object key:", object_key)
    print("Original SHA-256:", original_hash)

    client.put_object(
        Bucket=bucket,
        Key=object_key,
        Body=content,
        ContentType="text/plain",
    )

    try:
        print("Upload successful.")

        metadata = client.head_object(
            Bucket=bucket,
            Key=object_key,
        )

        print("File size:", metadata["ContentLength"])
        print("Content type:", metadata["ContentType"])

        response = client.get_object(
            Bucket=bucket,
            Key=object_key,
        )

        with response["Body"] as stream:
            downloaded = stream.read()

        downloaded_hash = hashlib.sha256(downloaded).hexdigest()

        print("Downloaded SHA-256:", downloaded_hash)

        if original_hash != downloaded_hash:
            raise RuntimeError("File integrity check failed.")

        print("File integrity verified.")

    finally:
        client.delete_object(
            Bucket=bucket,
            Key=object_key,
        )

        print("Deletion requested.")

    try:
        client.head_object(
            Bucket=bucket,
            Key=object_key,
        )
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise

        print("Deletion verified.")
    else:
        raise RuntimeError("Object still exists after deletion.")


if __name__ == "__main__":
    main()
