import pytest

from backend.attachment_validation import (
    MAX_FILE_SIZE,
    validate_file_size,
    validate_content_type,
    validate_file_signature,
)


def test_empty_file_rejected():
    with pytest.raises(ValueError):
        validate_file_size(b"")


def test_file_at_size_limit_accepted():
    validate_file_size(b"a" * MAX_FILE_SIZE)


def test_oversized_file_rejected():
    with pytest.raises(ValueError):
        validate_file_size(b"a" * (MAX_FILE_SIZE + 1))


@pytest.mark.parametrize(
    "content_type",
    [
        "image/png",
        "image/jpeg",
        "text/plain",
    ],
)
def test_allowed_content_types(content_type):
    validate_content_type(content_type)


@pytest.mark.parametrize(
    "content_type",
    [
        "application/pdf",
        "application/zip",
        "text/html",
        "",
    ],
)
def test_disallowed_content_types(content_type):
    with pytest.raises(ValueError):
        validate_content_type(content_type)


@pytest.mark.parametrize(
    "content, content_type",
    [
        (b"\x89PNG\r\n\x1a\nexample", "image/png"),
        (b"\xff\xd8\xffexample", "image/jpeg"),
        (b"Hello world", "text/plain"),
        ("你好世界".encode("utf-8"), "text/plain"),
    ],
)
def test_valid_file_signatures(content, content_type):
    validate_file_signature(content, content_type)


@pytest.mark.parametrize(
    "content, content_type",
    [
        (b"fake image", "image/png"),
        (b"fake image", "image/jpeg"),
        (b"\xff\xd8\xffexample", "image/png"),
        (b"\x89PNG\r\n\x1a\nexample", "image/jpeg"),
    ],
)
def test_mismatched_file_signatures(content, content_type):
    with pytest.raises(ValueError):
        validate_file_signature(content, content_type)


def test_text_with_null_bytes_rejected():
    with pytest.raises(ValueError, match="null bytes"):
        validate_file_signature(b"Hello\x00world", "text/plain")


def test_invalid_utf8_rejected():
    with pytest.raises(ValueError, match="Cannot read text"):
        validate_file_signature(b"\xff\xfe", "text/plain")


def test_signature_rejects_unsupported_content_type():
    with pytest.raises(ValueError, match="Bad file format"):
        validate_file_signature(b"example", "application/pdf")
