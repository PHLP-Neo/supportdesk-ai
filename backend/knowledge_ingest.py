from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.models import KnowledgeChunk, KnowledgeDocument, KnowledgeDocumentRevision

MAX_DOCUMENT_BYTES = 1024 * 1024
CHUNK_WORDS = 180
CHUNK_OVERLAP = 40
CHUNKER_VERSION = "word-window-180-40-v1"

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


def store_document(
    db: Session,
    *,
    organisation_id: int,
    product_version: str,
    source_key: str,
    title: str,
    source_url: str,
    content: bytes,
) -> bool:
    digest, chunks = prepare_document(content)

    document_id = db.scalar(
        insert(KnowledgeDocument)
        .values(
            organisation_id=organisation_id,
            product_version=product_version,
            source_key=source_key,
        )
        .on_conflict_do_nothing(
            constraint="uq_knowledge_documents_org_version_source",
        )
        .returning(KnowledgeDocument.id)
    )

    if document_id is None:
        document_id = db.execute(
            select(KnowledgeDocument.id).where(
                KnowledgeDocument.organisation_id == organisation_id,
                KnowledgeDocument.product_version == product_version,
                KnowledgeDocument.source_key == source_key,
            )
        ).scalar_one()

    revision_id = db.scalar(
        insert(KnowledgeDocumentRevision)
        .values(
            document_id=document_id,
            title=title,
            source_url=source_url,
            content_sha256=digest,
            chunker_version=CHUNKER_VERSION,
        )
        .on_conflict_do_nothing(
            constraint="uq_knowledge_revisions_document_hash_chunker",
        )
        .returning(KnowledgeDocumentRevision.id)
    )

    if revision_id is None:
        return False

    db.add_all(
        [
            KnowledgeChunk(
                revision_id=revision_id,
                ordinal=ordinal,
                start_word=chunk.start_word,
                end_word=chunk.end_word,
                text=chunk.text,
            )
            for ordinal, chunk in enumerate(chunks)
        ]
    )
    db.flush()
    return True
