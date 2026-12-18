from sqlalchemy.orm import Session

from backend.knowledge_ingest import store_document
from backend.knowledge_publish import publish_knowledge
from backend.knowledge_search import published_chunks, search_knowledge, search_pgvector
from backend.knowledge_semantic import DIMENSIONS, MODEL_NAME
from backend.models import KnowledgeChunkEmbedding
from backend.retire_knowledge import retire_document

def test_search_only_reads_the_current_publication_in_scope(
    db_connection,
    ticket_accounts,
):
    scope = {
        "organisation_id": ticket_accounts["owner"]["organisation_id"],
        "product_version": "v1",
    }
    source = {**scope, "source_key": "login.md", "title": "Login"}
    old_url = "https://docs.example.invalid/a/login.md"
    new_url = "https://docs.example.invalid/b/login.md"

    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as db:
        assert store_document(
            db,
            **source,
            source_url=old_url,
            content=b"Reset your password from the login screen.",
        )
        assert search_knowledge(db, **scope, query="password") == []

        first = publish_knowledge(db, **scope)
        assert store_document(
            db,
            **source,
            source_url=new_url,
            content=b"Reset your password from your account settings.",
        )

        hits = search_knowledge(db, **scope, query="password")
        assert len(hits) == 1
        assert hits[0].publication_id == first.id
        assert hits[0].source_url == old_url
        old_revision_id = hits[0].revision_id

        second = publish_knowledge(db, **scope)
        hits = search_knowledge(db, **scope, query="password")
        assert len(hits) == 1
        assert hits[0].publication_id == second.id
        assert hits[0].revision_id != old_revision_id
        assert hits[0].source_url == new_url
        assert "account settings" in hits[0].passage

        assert (
            search_knowledge(
                db,
                organisation_id=scope["organisation_id"],
                product_version="v2",
                query="password",
            )
            == []
        )

        assert (
            search_knowledge(
                db,
                organisation_id=ticket_accounts["foreign_agent"]["organisation_id"],
                product_version="v1",
                query="password",
            )
            == []
        )


def test_search_falls_back_when_semantic_ranking_is_unavailable(
    db_connection, ticket_accounts, monkeypatch, tmp_path,
):
    from backend import knowledge_search as search_module
    from backend.config import settings

    scope = {
        "organisation_id": ticket_accounts["owner"]["organisation_id"],
        "product_version": "v1",
    }
    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as db:
        store_document(
            db,
            **scope,
            source_key="login.md",
            title="Login",
            source_url="https://docs.example.invalid/login.md",
            content=b"Reset your password from the login screen.",
        )
        publication = publish_knowledge(db, **scope)
        (tmp_path / f"publication-{publication.id}.npz").touch()
        monkeypatch.setattr(settings, "knowledge_index_dir", tmp_path)
        monkeypatch.setattr(settings, "knowledge_embedding_model_dir", tmp_path)

        calls = []

        def rank(*args):
            calls.append(args)
            return [(0, 0.9)]

        monkeypatch.setattr(search_module, "rank_with_deadline", rank)
        hits = search_knowledge(db, **scope, query="How do I recover my account?")
        assert len(hits) == 1
        assert hits[0].publication_id == publication.id
        assert hits[0].score == 0.9

        wrong_scope = {**scope, "product_version": "wrong-version"}
        assert search_knowledge(db, **wrong_scope, query="password") == []
        foreign_scope = {**scope, "organisation_id": ticket_accounts["foreign_agent"]["organisation_id"]}
        assert search_knowledge(db, **foreign_scope, query="password") == []
        assert len(calls) == 1

        monkeypatch.setattr(search_module, "rank_with_deadline", lambda *args: None)
        hits = search_knowledge(db, **scope, query="password")
        assert len(hits) == 1
        assert hits[0].publication_id == publication.id
        assert hits[0].score != 0.9


def test_semantic_draft_appends_neighbours_without_reordering_search(
    db_connection, ticket_accounts, monkeypatch, tmp_path,
):
    from backend import knowledge_search as search_module
    from backend.config import settings

    scope = {
        "organisation_id": ticket_accounts["owner"]["organisation_id"],
        "product_version": "v1",
    }
    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as db:
        for key, word_count in (("long", 700), ("short", 10)):
            store_document(
                db,
                **scope,
                source_key=f"{key}.md",
                title=key,
                source_url=f"https://docs.example.invalid/{key}.md",
                content=b" ".join(f"term-{i}".encode() for i in range(word_count)),
            )
        publication = publish_knowledge(db, **scope)
        (tmp_path / f"publication-{publication.id}.npz").touch()
        monkeypatch.setattr(settings, "knowledge_index_dir", tmp_path)
        monkeypatch.setattr(settings, "knowledge_embedding_model_dir", tmp_path)
        monkeypatch.setattr(
            search_module,
            "rank_with_deadline",
            lambda *args: [(1, 0.9), (4, 0.8), (5, 0.7)],
        )

        query = {**scope, "query": "term", "limit": 3}
        ranked = search_knowledge(db, **query)
        expanded = search_knowledge(db, **query, include_neighbours=True)
        assert expanded[:3] == ranked
        assert [(hit.title, hit.ordinal) for hit in expanded] == [
            ("long", 1), ("long", 4), ("short", 0), ("long", 0), ("long", 2),
        ]
        assert all(hit.publication_id == publication.id for hit in expanded)

        monkeypatch.setattr(
            search_module,
            "rank_with_deadline",
            lambda *args: [(0, 0.9), (1, 0.8), (5, 0.7)],
        )
        at_boundary = search_knowledge(db, **query, include_neighbours=True)
        assert len(at_boundary) == 3
        assert len({hit.chunk_id for hit in at_boundary}) == 3


def test_pgvector_reads_only_current_active_chunks_in_scope(
    db_connection, ticket_accounts
):
    scope = {
        "organisation_id": ticket_accounts["owner"]["organisation_id"],
        "product_version": "v1",
    }
    source = {"source_key": "login.md", "title": "Login"}
    old_url = "https://docs.example.invalid/old/login.md"
    new_url = "https://docs.example.invalid/new/login.md"
    vector = [1.0] + [0.0] * (DIMENSIONS - 1)

    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as db:
        assert store_document(
            db,
            **scope,
            **source,
            source_url=old_url,
            content=b"Reset your password from the login screen.",
        )
        first = publish_knowledge(db, **scope)
        (old_chunk,) = published_chunks(db, **scope)
        db.add(
            KnowledgeChunkEmbedding(
                chunk_id=old_chunk.chunk_id,
                model_key=MODEL_NAME,
                embedding=vector,
            )
        )
        db.flush()

        hits = search_pgvector(db, **scope, query_embedding=vector)
        assert [(hit.publication_id, hit.source_url) for hit in hits] == [
            (first.id, old_url)
        ]

        assert store_document(
            db,
            **scope,
            **source,
            source_url=new_url,
            content=b"Reset your password from your account settings.",
        )
        second = publish_knowledge(db, **scope)
        (new_chunk,) = published_chunks(db, **scope)
        db.add(
            KnowledgeChunkEmbedding(
                chunk_id=new_chunk.chunk_id,
                model_key=MODEL_NAME,
                embedding=vector,
            )
        )
        db.flush()

        hits = search_pgvector(db, **scope, query_embedding=vector)
        assert [(hit.publication_id, hit.source_url) for hit in hits] == [
            (second.id, new_url)
        ]
        assert (
            search_pgvector(
                db,
                **dict(scope, product_version="v2"),
                query_embedding=vector,
            )
            == []
        )
        assert (
            search_pgvector(
                db,
                **dict(
                    scope,
                    organisation_id=ticket_accounts["foreign_agent"]["organisation_id"],
                ),
                query_embedding=vector,
            )
            == []
        )

        assert retire_document(db, **scope, source_key="login.md")
        assert search_pgvector(db, **scope, query_embedding=vector) == []


def test_pgvector_and_hybrid_modes_route_and_fall_back(
    db_connection,
    ticket_accounts,
    monkeypatch,
    tmp_path,
):
    from backend import knowledge_search as search_module
    from backend.config import settings

    scope = {
        "organisation_id": ticket_accounts["owner"]["organisation_id"],
        "product_version": "v1",
    }
    query_vector = [1.0] + [0.0] * (DIMENSIONS - 1)
    calls = []

    def encode(model_dir, query, timeout):
        calls.append(query)
        return query_vector

    monkeypatch.setattr(settings, "knowledge_retrieval_mode", "pgvector")
    monkeypatch.setattr(settings, "knowledge_embedding_model_dir", tmp_path)
    monkeypatch.setattr(search_module, "embed_query_with_deadline", encode)

    with Session(bind=db_connection, join_transaction_mode="create_savepoint") as db:
        assert store_document(
            db,
            **scope,
            source_key="login.md",
            title="Login",
            source_url="https://docs.example.invalid/login.md",
            content=b"Reset your password from the login screen.",
        )
        assert store_document(
            db,
            **scope,
            source_key="settings.md",
            title="Settings",
            source_url="https://docs.example.invalid/settings.md",
            content=b"Open your account settings.",
        )
        publish_knowledge(db, **scope)
        chunks = {hit.title: hit for hit in published_chunks(db, **scope)}

        db.add(
            KnowledgeChunkEmbedding(
                chunk_id=chunks["Settings"].chunk_id,
                model_key=MODEL_NAME,
                embedding=query_vector,
            )
        )
        db.flush()
        assert [
            hit.title for hit in search_knowledge(db, **scope, query="password")
        ] == ["Login"]
        assert calls == []

        db.add(
            KnowledgeChunkEmbedding(
                chunk_id=chunks["Login"].chunk_id,
                model_key=MODEL_NAME,
                embedding=[0.0, 1.0] + [0.0] * (DIMENSIONS - 2),
            )
        )
        db.flush()
        assert [
            hit.title for hit in search_knowledge(db, **scope, query="password")
        ] == [
            "Settings",
            "Login",
        ]
        assert calls == ["password"]

        monkeypatch.setattr(search_module, "embed_query_with_deadline", lambda *_: None)
        assert [
            hit.title for hit in search_knowledge(db, **scope, query="password")
        ] == ["Login"]
        monkeypatch.setattr(settings, "knowledge_retrieval_mode", "hybrid")
        monkeypatch.setattr(search_module, "embed_query_with_deadline", encode)

        # Only "password" matches. OR keyword retrieval still supplies Login.
        hybrid_query = "password rhinoceros"
        hits = search_knowledge(db, **scope, query=hybrid_query, limit=2)
        assert [hit.title for hit in hits] == ["Login", "Settings"]
        assert hits[0].score > hits[1].score

        hits = search_knowledge(db, **scope, query=hybrid_query, limit=1)
        assert [hit.title for hit in hits] == ["Login"]

        monkeypatch.setattr(search_module, "embed_query_with_deadline", lambda *_: None)
        hits = search_knowledge(db, **scope, query=hybrid_query)
        assert [hit.title for hit in hits] == ["Login"]
