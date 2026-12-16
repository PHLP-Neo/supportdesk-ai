"""Precompute the vector index for one current knowledge publication."""

import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from sqlalchemy.orm import Session

from backend.database import engine
from backend.knowledge_search import published_chunks
from backend.knowledge_semantic import (
    DIMENSIONS,
    corpus_signature,
    index_path,
    load_model,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--organisation-id", type=int, required=True)
    parser.add_argument("--product-version", required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    with Session(engine) as db:
        hits = published_chunks(db, args.organisation_id, args.product_version)
    if not hits:
        parser.error("No chunks in the current publication for this scope")

    model = load_model(args.model_dir)
    passages = [hit.passage for hit in hits]
    vectors = np.stack(list(model.passage_embed(passages, batch_size=1))).astype(np.float32)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if vectors.shape != (len(hits), DIMENSIONS) or not np.isfinite(norms).all() or (norms <= 0).any():
        raise ValueError("The embedding model returned invalid document vectors")
    vectors /= norms

    signature = corpus_signature(args.organisation_id, args.product_version, hits)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    destination = index_path(args.output_dir, hits[0].publication_id)
    with NamedTemporaryFile(dir=args.output_dir, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            np.savez(temporary, signature=signature, vectors=vectors)
        except BaseException:
            temporary.close()
            temporary_path.unlink(missing_ok=True)
            raise
    try:
        temporary_path.replace(destination)
    finally:
        temporary_path.unlink(missing_ok=True)
    print(f"Indexed {len(hits)} published chunks in {destination}")


if __name__ == "__main__":
    main()
