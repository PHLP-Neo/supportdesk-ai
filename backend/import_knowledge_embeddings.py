"""Import a precomputed index for one current knowledge publication."""

import argparse
from pathlib import Path

import numpy as np
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.database import engine
from backend.knowledge_search import published_chunks
from backend.knowledge_semantic import DIMENSIONS, MODEL_NAME, corpus_signature
from backend.models import KnowledgeChunkEmbedding


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--organisation-id", type=int, required=True)
    parser.add_argument("--product-version", required=True)
    args = parser.parse_args()

    with np.load(args.archive, allow_pickle=False) as archive:
        signature = archive["signature"].item()
        vectors = archive["vectors"]

    with Session(engine) as db, db.begin():
        hits = published_chunks(db, args.organisation_id, args.product_version)
        if not hits:
            parser.error("No chunks in the current publication for this scope")

        if signature != corpus_signature(
            args.organisation_id, args.product_version, hits
        ):
            parser.error("Archive does not match the current publication")

        if vectors.shape != (len(hits), DIMENSIONS) or not np.isfinite(vectors).all():
            parser.error("Archive has invalid embedding dimensions or values")

        if not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-4):
            parser.error("Archive embeddings must be unit-normalized")

        rows = [
            {
                "chunk_id": hit.chunk_id,
                "model_key": MODEL_NAME,
                "embedding": vector.tolist(),
            }
            for hit, vector in zip(hits, vectors, strict=True)
        ]
        statement = insert(KnowledgeChunkEmbedding)
        db.execute(
            statement.on_conflict_do_update(
                index_elements=[
                    KnowledgeChunkEmbedding.chunk_id,
                    KnowledgeChunkEmbedding.model_key,
                ],
                set_={"embedding": statement.excluded.embedding},
            ),
            rows,
        )

    print(f"Stored {len(rows)} embeddings for publication {hits[0].publication_id}")


if __name__ == "__main__":
    main()
