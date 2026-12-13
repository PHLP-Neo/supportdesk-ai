MAX_FILE_SIZE = 5 * 1024 * 1024

ALLOWED_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "text/plain",
}

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"


def validate_file_size(content: bytes) -> None:
    if not content:
        raise ValueError("Empty file!")
    if len(content) > MAX_FILE_SIZE:
        raise ValueError("File too large!")


def validate_content_type(content_type: str) -> None:
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise ValueError("Bad file format!")


def validate_file_signature(
    content: bytes,
    content_type: str,
) -> None:
    validate_content_type(content_type)

    if content_type == "image/png":
        if not content.startswith(PNG_SIGNATURE):
            raise ValueError("Not actually a PNG")
    elif content_type == "image/jpeg":
        if not content.startswith(JPEG_SIGNATURE):
            raise ValueError("Not actually a JPEG")
    elif content_type == "text/plain":
        if b"\x00" in content:
            raise ValueError("Text file contains null bytes.")
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("Cannot read text.")
