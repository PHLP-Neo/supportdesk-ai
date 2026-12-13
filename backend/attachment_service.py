import hashlib
from dataclasses import dataclass
from uuid import uuid4

from backend.attachment_validation import (
    validate_file_size,
    validate_file_signature,
)


@dataclass(frozen=True)
class PreparedAttachment:
    original_filename: str
    object_key: str
    content_type: str
    size_bytes: int
    sha256: str


def prepare_attachment(
    *,
    organisation_id: int,
    ticket_id: int,
    filename: str,
    content_type: str,
    content: bytes,
) -> PreparedAttachment:

    filename = filename.strip()

    if not filename or len(filename) > 255:
        raise ValueError("Invalid filename")

    if "/" in filename or "\\" in filename:
        raise ValueError("Invalid filename")

    if any(ord(char) < 32 or ord(char) == 127 for char in filename):
        raise ValueError("Invalid filename")

    if filename in {".", ".."}:
        raise ValueError("Invalid filename")

    validate_file_size(content)
    validate_file_signature(content, content_type)

    file_hash = hashlib.sha256(content).hexdigest()

    object_key = (
        f"organisations/{organisation_id}/" f"tickets/{ticket_id}/" f"{uuid4()}"
    )

    return PreparedAttachment(
        original_filename=filename,
        object_key=object_key,
        content_type=content_type,
        size_bytes=len(content),
        sha256=file_hash,
    )
