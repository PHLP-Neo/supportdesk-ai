from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session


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


KEYWORD_SQL = text("""
    WITH search_query AS (
        SELECT plainto_tsquery('english', :query) AS terms
    )
    SELECT
        p.id AS publication_id,
        r.id AS revision_id,
        c.id AS chunk_id,
        r.title,
        r.source_url,
        c.ordinal,
        c.text AS passage,
        ts_rank(to_tsvector('english', c.text), q.terms) AS score
    FROM knowledge_publications p
    JOIN knowledge_publication_documents pd ON pd.publication_id = p.id
    JOIN knowledge_document_revisions r ON r.id = pd.revision_id
    JOIN knowledge_chunks c ON c.revision_id = r.id
    CROSS JOIN search_query q
    WHERE p.organisation_id = :organisation_id
      AND p.product_version = :product_version
      AND p.is_current
      AND to_tsvector('english', c.text) @@ q.terms
    ORDER BY score DESC, c.id
    LIMIT :limit
""")


def search_knowledge(
    db: Session,
    *,
    organisation_id: int,
    product_version: str,
    query: str,
    limit: int = 5,
) -> list[KnowledgeHit]:
    if not 1 <= limit <= 20:
        raise ValueError("Search limit must be between 1 and 20")
    if not query.strip():
        return []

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
