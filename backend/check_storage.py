from backend.storage import StorageSettings, create_storage_client


def main():
    settings = StorageSettings()
    client = create_storage_client(settings)

    response = client.head_bucket(
        Bucket=settings.storage_bucket,
    )

    print("Storage endpoint:", settings.storage_endpoint)
    print("Bucket:", settings.storage_bucket)
    print("HTTP status:", response["ResponseMetadata"]["HTTPStatusCode"])


if __name__ == "__main__":
    main()
