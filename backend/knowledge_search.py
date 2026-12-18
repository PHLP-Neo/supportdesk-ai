from dataclasses import dataclass, replace

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from backend.config import settings
from backend.knowledge_semantic import (
    DIMENSIONS,
    MODEL_NAME,
    corpus_signature,
    index_path,
    rank_with_deadline,
)

@dataclass(frozen=True)
class KnowledgeHit:
    publication_id: int
    revision_id: int
    chunk_id: int
    title: str
    source_url: str
    ordinal: int
    passage: str
    score: float


HIT_COLUMNS = """
    p.id AS publication_id,
    r.id AS revision_id,
    c.id AS chunk_id,
    r.title,
    r.source_url,
    c.ordinal,
    c.text AS passage
"""

PUBLICATION_JOINS = """
    FROM knowledge_publications p
    JOIN knowledge_publication_documents pd ON pd.publication_id = p.id
    JOIN knowledge_documents d ON d.id = pd.document_id
    JOIN knowledge_document_revisions r ON r.id = pd.revision_id
    JOIN knowledge_chunks c ON c.revision_id = r.id
"""

PUBLICATION_SCOPE = """
    WHERE p.organisation_id = :organisation_id
    AND p.product_version = :product_version
    AND p.is_current
    AND d.retired_at IS NULL
"""

KEYWORD_SQL = text(f"""
    WITH search_query AS (
        SELECT plainto_tsquery('english', :query) AS terms
    )
    SELECT {HIT_COLUMNS}, ts_rank(to_tsvector('english', c.text), q.terms) AS score
    {PUBLICATION_JOINS}
    CROSS JOIN search_query q
    {PUBLICATION_SCOPE}
      AND to_tsvector('english', c.text) @@ q.terms
    ORDER BY score DESC, c.id
    LIMIT :limit
""")

PGVECTOR_SQL = text(f"""
    WITH query_vector AS (
        SELECT CAST(:query_embedding AS vector({DIMENSIONS})) AS embedding
    )
    SELECT {HIT_COLUMNS}, 1 - (e.embedding <=> q.embedding) AS score
    {PUBLICATION_JOINS}
    JOIN knowledge_chunk_embeddings e
      ON e.chunk_id = c.id AND e.model_key = :model_key
    CROSS JOIN query_vector q
    {PUBLICATION_SCOPE}
    ORDER BY e.embedding <=> q.embedding, c.id
    LIMIT :limit
""").bindparams(bindparam("query_embedding", type_=VECTOR(DIMENSIONS)))

PUBLISHED_CHUNKS_SQL = text(f"""
    SELECT {HIT_COLUMNS}, CAST(0.0 AS double precision) AS score
    {PUBLICATION_JOINS}
    {PUBLICATION_SCOPE}
    ORDER BY c.id
""")


def published_chunks(db: Session, organisation_id: int, product_version: str) -> list[KnowledgeHit]:
    rows = db.execute(
        PUBLISHED_CHUNKS_SQL,
        {"organisation_id": organisation_id, "product_version": product_version},
    ).mappings()
    return [KnowledgeHit(**row) for row in rows]


def _append_neighbours(ranked: list[KnowledgeHit], published: list[KnowledgeHit]) -> list[KnowledgeHit]:
    if not ranked or len(ranked) >= 5:
        return ranked

    anchor = ranked[0]
    selected_ids = {hit.chunk_id for hit in ranked}
    neighbours = [
        hit for hit in published
        if hit.revision_id == anchor.revision_id
        and abs(hit.ordinal - anchor.ordinal) == 1
        and hit.chunk_id not in selected_ids
    ]
    return (ranked + sorted(neighbours, key=lambda hit: hit.ordinal))[:5]


def search_pgvector(
    db: Session,
    *,
    organisation_id: int,
    product_version: str,
    query_embedding: list[float],
    limit: int = 5,
) -> list[KnowledgeHit]:
    if not 1 <= limit <= 20:
        raise ValueError("Search limit must be between 1 and 20")

    rows = db.execute(
        PGVECTOR_SQL,
        {
            "organisation_id": organisation_id,
            "product_version": product_version,
            "query_embedding": query_embedding,
            "model_key": MODEL_NAME,
            "limit": limit,
        },
    ).mappings()
    return [KnowledgeHit(**row) for row in rows]


def search_knowledge(
    db: Session,
    *,
    organisation_id: int,
    product_version: str,
    query: str,
    limit: int = 5,
    include_neighbours: bool = False,
) -> list[KnowledgeHit]:
    if not 1 <= limit <= 20:
        raise ValueError("Search limit must be between 1 and 20")
    if not query.strip():
        return []

    index_dir = settings.knowledge_index_dir
    model_dir = settings.knowledge_embedding_model_dir
    if index_dir is not None and model_dir is not None:
        hits = published_chunks(db, organisation_id, product_version)
        if not hits:
            return []
        path = index_path(index_dir, hits[0].publication_id)
        if path.is_file():
            ranked = rank_with_deadline(
                path,
                corpus_signature(organisation_id, product_version, hits),
                len(hits),
                model_dir,
                query,
                limit,
                settings.knowledge_embedding_timeout_seconds,
            )
            if ranked is not None:
                results = [replace(hits[index], score=score) for index, score in ranked]
                return _append_neighbours(results, hits) if include_neighbours else results

    rows = db.execute(
        KEYWORD_SQL,
        {
            "organisation_id": organisation_id,
            "product_version": product_version,
            "query": query,
            "limit": limit,
        },
    ).mappings()
    return [KnowledgeHit(**row) for row in rows]
