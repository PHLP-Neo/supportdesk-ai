"""Optional, offline vector retrieval for published knowledge."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from functools import lru_cache
from hashlib import sha256
import json
import logging
from pathlib import Path
from threading import Lock

MODEL_NAME = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384
logger = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="knowledge-embedding")
_lock = Lock()
_pending = None


def corpus_signature(organisation_id, product_version, hits):
    """Bind an index to the exact scope and ordered publication contents."""
    contents = [
        MODEL_NAME,
        organisation_id,
        product_version,
        [[hit.publication_id, hit.chunk_id, hit.passage] for hit in hits],
    ]
    return sha256(json.dumps(contents, ensure_ascii=False).encode("utf-8")).hexdigest()


def index_path(index_dir, publication_id):
    return index_dir / f"publication-{publication_id}.npz"


@lru_cache(maxsize=1)
def load_model(path: Path):
    if not path.is_dir():
        raise FileNotFoundError("Semantic model directory is missing")
    from fastembed import TextEmbedding

    return TextEmbedding(
        model_name=MODEL_NAME,
        specific_model_path=str(path),
        local_files_only=True,
        threads=1,
        enable_cpu_mem_arena=False,
    )


@lru_cache(maxsize=1)
def _load_index(path, _modified_ns, _size):
    import numpy as np

    with np.load(path, allow_pickle=False) as archive:
        return archive["signature"].item(), archive["vectors"]


def _embed_query(model_path, query):
    import numpy as np

    vector = np.asarray(next(load_model(model_path).query_embed(query)))
    norm = np.linalg.norm(vector)
    if vector.shape != (DIMENSIONS,) or not np.isfinite(norm) or norm <= 0:
        return None
    return vector / norm


def _rank(path, signature, count, model_path, query, limit):
    import numpy as np

    info = path.stat()
    saved_signature, vectors = _load_index(path, info.st_mtime_ns, info.st_size)
    if saved_signature != signature or vectors.shape != (count, DIMENSIONS):
        return None
    if not np.isfinite(vectors).all():
        return None

    vector = _embed_query(model_path, query)
    if vector is None:
        return None
    scores = vectors @ vector
    if not np.isfinite(scores).all():
        return None
    indexes = np.argsort(-scores, kind="stable")[:limit]
    return [(int(index), float(scores[index])) for index in indexes]


def _run_with_deadline(operation, *args, timeout):
    global _pending
    with _lock:
        if _pending is not None and not _pending.done():
            return None
        future = _executor.submit(operation, *args)
        _pending = future

    try:
        return future.result(timeout=timeout)
    except TimeoutError:
        logger.warning("Semantic knowledge search timed out")
    except Exception as error:
        logger.warning(
            "Semantic knowledge search unavailable (%s)", type(error).__name__
        )
    return None


def rank_with_deadline(path, signature, count, model_path, query, limit, timeout):
    return _run_with_deadline(
        _rank, path, signature, count, model_path, query, limit, timeout=timeout
    )


def embed_query_with_deadline(model_path, query, timeout):
    vector = _run_with_deadline(_embed_query, model_path, query, timeout=timeout)
    return vector.tolist() if vector is not None else None
