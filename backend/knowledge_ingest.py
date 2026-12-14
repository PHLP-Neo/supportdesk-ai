from dataclasses import dataclass
from hashlib import sha256

MAX_DOCUMENT_BYTES = 1024 * 1024
CHUNK_WORDS = 180
CHUNK_OVERLAP = 40


@dataclass(frozen=True)
class DocumentChunk:
    start_word: int
    end_word: int
    text: str


def prepare_document(content: bytes) -> tuple[str, list[DocumentChunk]]:
    if len(content) > MAX_DOCUMENT_BYTES:
        raise ValueError("Document exceeds 1 MiB")

    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Document must be UTF-8") from exc

    lines = [
        line for line in text.splitlines() if not line.strip().startswith(("{*", "///"))
    ]
    words = " ".join(lines).split()
    if not words:
        raise ValueError("Document has no searchable text")

    chunks = []
    stride = CHUNK_WORDS - CHUNK_OVERLAP
    for start in range(0, len(words), stride):
        end = min(start + CHUNK_WORDS, len(words))
        chunks.append(DocumentChunk(start, end, " ".join(words[start:end])))
        if end == len(words):
            break

    return sha256(content).hexdigest(), chunks
