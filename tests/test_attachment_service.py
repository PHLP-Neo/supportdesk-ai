import hashlib
from uuid import UUID

import pytest

from backend.attachment_service import prepare_attachment


def prepare_example(
    filename="example.txt",
    content=b"Hello World",
    content_type="text/plain",
):
    return prepare_attachment(
        organisation_id=1,
        ticket_id=3,
        filename=filename,
        content_type=content_type,
        content=content,
    )


def test_prepare_attachment_metadata():
    result = prepare_example()

    assert result.original_filename == "example.txt"
    assert result.content_type == "text/plain"
    assert result.size_bytes == 11
    assert result.sha256 == hashlib.sha256(b"Hello World").hexdigest()


def test_storage_key_structure():
    result = prepare_example()

    assert result.object_key.startswith("organisations/1/tickets/3/")

    identifier = result.object_key.split("/")[-1]

    assert UUID(identifier).version == 4


def test_identical_content_generates_unique_keys():
    first = prepare_example()
    second = prepare_example()

    assert first.sha256 == second.sha256
    assert first.object_key != second.object_key


def test_filename_is_trimmed():
    result = prepare_example(filename="  example.txt  ")

    assert result.original_filename == "example.txt"


@pytest.mark.parametrize(
    "filename",
    [
        "",
        "   ",
        ".",
        "..",
        "../example.txt",
        "folder/example.txt",
        "folder\\example.txt",
        "example\x00.txt",
        "example\n.txt",
        "a" * 256,
    ],
)
def test_invalid_filename_rejected(filename):
    with pytest.raises(ValueError, match="Invalid filename"):
        prepare_example(filename=filename)


def test_empty_content_rejected():
    with pytest.raises(ValueError):
        prepare_example(content=b"")


def test_invalid_signature_rejected():
    with pytest.raises(ValueError):
        prepare_example(
            filename="example.png",
            content=b"Fake image",
            content_type="image/png",
        )
