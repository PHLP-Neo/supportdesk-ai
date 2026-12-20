from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CHAR,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text as sql_text,
)

from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB
from backend.database import Base

from pgvector.sqlalchemy import VECTOR

class Organisation(Base):
    __tablename__ = "organisations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    demo_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )

    resolution_webhook_destination: Mapped[str | None] = mapped_column(String(40))


class User(Base):
    __tablename__ = "users"

    __table_args__ = (
        UniqueConstraint(
            "organisation_id",
            "id",
            name="uq_users_organisation_id",
        ),
        CheckConstraint(
            "role IN ('customer', 'agent', 'admin')",
            name="ck_users_role",
        ),
        CheckConstraint(
            "email = lower(email)",
            name="ck_users_email_lowercase",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"),
        index=True,
    )
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(
        String(20),
        server_default="customer",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class OrganisationInvitation(Base):
    __tablename__ = "organisation_invitations"

    __table_args__ = (
        ForeignKeyConstraint(
            ["organisation_id", "created_by_id"],
            ["users.organisation_id", "users.id"],
            name="fk_organisation_invitations_creator",
        ),
        CheckConstraint(
            "role IN ('customer', 'agent', 'admin')",
            name="ck_organisation_invitations_role",
        ),
        CheckConstraint(
            "email = lower(trim(email))",
            name="ck_organisation_invitations_email",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"),
        index=True,
    )
    created_by_id: Mapped[int] = mapped_column()
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[str] = mapped_column(String(20))
    token_hash: Mapped[str] = mapped_column(CHAR(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class PendingRegistration(Base):
    __tablename__ = "pending_registrations"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    organisation_name: Mapped[str] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(CHAR(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Ticket(Base):
    __tablename__ = "tickets"

    __table_args__ = (
        UniqueConstraint(
            "organisation_id",
            "id",
            name="uq_tickets_organisation_id",
        ),
        ForeignKeyConstraint(
            ["organisation_id", "created_by_id"],
            ["users.organisation_id", "users.id"],
            name="fk_tickets_creator_organisation",
        ),
        ForeignKeyConstraint(
            ["organisation_id", "assigned_to_id"],
            ["users.organisation_id", "users.id"],
            name="fk_tickets_assignee_organisation",
        ),
        CheckConstraint(
            "status IN ('open', 'in_progress', 'resolved')",
            name="ck_tickets_status",
        ),
        CheckConstraint(
            "priority IN ('low', 'normal', 'high', 'urgent')",
            name="ck_tickets_priority",
        ),
        CheckConstraint(
            "category IN ('bug', 'feature', 'question', 'documentation')",
            name="ck_tickets_category",
        ),
        CheckConstraint(
            "length(trim(title)) > 0",
            name="ck_tickets_title_not_empty",
        ),
        CheckConstraint(
            "length(description) <= 20000",
            name="ck_tickets_description_length",
        ),
        CheckConstraint(
            "version > 0",
            name="ck_tickets_version_positive",
        ),
        Index(
            "ix_tickets_organisation_status_created",
            "organisation_id",
            "status",
            "created_at",
        ),
        Index(
            "ix_tickets_org_status_priority_category_created_id",
            "organisation_id",
            "status",
            "priority",
            "category",
            sql_text("created_at DESC"),
            sql_text("id DESC"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"),
    )
    created_by_id: Mapped[int] = mapped_column()
    assigned_to_id: Mapped[int | None] = mapped_column()

    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(30))
    priority: Mapped[str] = mapped_column(
        String(20),
        server_default="normal",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        server_default="open",
    )
    version: Mapped[int] = mapped_column(server_default="1")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class LoginSession(Base):
    __tablename__ = "login_sessions"

    token_hash: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
    )


class Comment(Base):
    __tablename__ = "comments"

    __table_args__ = (
        ForeignKeyConstraint(
            ["organisation_id", "ticket_id"],
            ["tickets.organisation_id", "tickets.id"],
            name="fk_comments_ticket_organisation",
        ),
        ForeignKeyConstraint(
            ["organisation_id", "author_id"],
            ["users.organisation_id", "users.id"],
            name="fk_comments_author_organisation",
        ),
        CheckConstraint(
            "length(trim(body)) > 0",
            name="ck_comments_body_not_empty",
        ),
        CheckConstraint(
            "length(body) <= 20000",
            name="ck_comments_body_length",
        ),
        Index(
            "ix_comments_organisation_ticket_created",
            "organisation_id",
            "ticket_id",
            "created_at",
            "id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"),
    )

    ticket_id: Mapped[int] = mapped_column()
    author_id: Mapped[int] = mapped_column()
    author_role: Mapped[str | None] = mapped_column(String(20))
    body: Mapped[str] = mapped_column(Text)

    is_internal: Mapped[bool] = mapped_column(
        server_default="false",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class TicketAuditEvent(Base):
    __tablename__ = "ticket_audit_events"

    __table_args__ = (
        ForeignKeyConstraint(
            ["organisation_id", "ticket_id"],
            ["tickets.organisation_id", "tickets.id"],
            name="fk_ticket_audit_ticket_organisation",
        ),
        ForeignKeyConstraint(
            ["organisation_id", "actor_id"],
            ["users.organisation_id", "users.id"],
            name="fk_ticket_audit_actor_organisation",
        ),
        UniqueConstraint(
            "ticket_id",
            "version_after",
            name="uq_ticket_audit_version",
        ),
        CheckConstraint(
            "version_before > 0",
            name="ck_ticket_audit_version_positive",
        ),
        CheckConstraint(
            "version_after = version_before + 1",
            name="ck_ticket_audit_version_increment",
        ),
        Index(
            "ix_ticket_audit_organisation_ticket_created",
            "organisation_id",
            "ticket_id",
            "created_at",
            "id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"),
    )

    ticket_id: Mapped[int] = mapped_column()
    actor_id: Mapped[int] = mapped_column()

    version_before: Mapped[int] = mapped_column()
    version_after: Mapped[int] = mapped_column()

    changes: Mapped[dict] = mapped_column(JSONB)
    classification_feedback: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True)
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class BackgroundJob(Base):
    __tablename__ = "background_jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organisation_id", "ticket_id"],
            ["tickets.organisation_id", "tickets.id"],
            name="fk_background_job_ticket_organisation",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organisation_id", "requested_by_id"],
            ["users.organisation_id", "users.id"],
            name="fk_background_job_requester_organisation",
        ),
        Index(
            "uq_background_job_resolution_ticket_version",
            "ticket_id",
            "ticket_version",
            unique=True,
            postgresql_where=sql_text("kind = 'ticket.resolved'"),
        ),
        CheckConstraint(
            "state IN ('queued', 'running', 'succeeded', 'failed')",
            name="ck_background_job_state",
        ),
        CheckConstraint("attempts >= 0", name="ck_background_job_attempts"),
        CheckConstraint(
            "(kind LIKE 'ticket.%' AND ticket_id IS NOT NULL AND ticket_version IS NOT NULL) "
            "OR (kind NOT LIKE 'ticket.%' AND ticket_id IS NULL "
            "AND ticket_version IS NULL AND requested_by_id IS NOT NULL)",
            name="ck_background_job_scope",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    organisation_id: Mapped[int]
    ticket_id: Mapped[int | None] = mapped_column()
    ticket_version: Mapped[int | None] = mapped_column()
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSONB)
    requested_by_id: Mapped[int | None] = mapped_column()
    result: Mapped[dict | None] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(String(16), server_default="queued")
    attempts: Mapped[int] = mapped_column(server_default="0")
    manual_retries: Mapped[int] = mapped_column(server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(64))
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    dispatch_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    lease_token: Mapped[str | None] = mapped_column(String(36))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class Attachment(Base):
    __tablename__ = "attachments"

    __table_args__ = (
        ForeignKeyConstraint(
            ["organisation_id", "ticket_id"],
            ["tickets.organisation_id", "tickets.id"],
            name="fk_attachments_ticket_organisation",
        ),
        ForeignKeyConstraint(
            ["organisation_id", "uploaded_by_id"],
            ["users.organisation_id", "users.id"],
            name="fk_attachments_uploader_organisation",
        ),
        UniqueConstraint(
            "object_key",
            name="uq_attachments_object_key",
        ),
        UniqueConstraint(
            "ticket_id",
            "sha256",
            name="uq_attachments_ticket_sha256",
        ),
        CheckConstraint(
            "size_bytes > 0",
            name="ck_attachments_positive_size",
        ),
        CheckConstraint(
            "length(trim(original_filename)) > 0",
            name="ck_attachments_filename_not_empty",
        ),
        CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'",
            name="ck_attachments_sha256_format",
        ),
        Index(
            "ix_attachments_organisation_ticket_created",
            "organisation_id",
            "ticket_id",
            "created_at",
            "id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"),
    )

    ticket_id: Mapped[int] = mapped_column()
    uploaded_by_id: Mapped[int] = mapped_column()

    original_filename: Mapped[str] = mapped_column(String(255))
    object_key: Mapped[str] = mapped_column(String(512))
    content_type: Mapped[str] = mapped_column(String(100))

    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(CHAR(64))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"

    __table_args__ = (
        UniqueConstraint(
            "organisation_id",
            "product_version",
            "source_key",
            name="uq_knowledge_documents_org_version_source",
        ),
        UniqueConstraint(
            "id",
            "organisation_id",
            "product_version",
            name="uq_knowledge_documents_id_scope",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"),
    )
    product_version: Mapped[str] = mapped_column(String(100))
    source_key: Mapped[str] = mapped_column(String(300))

    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class KnowledgeDocumentRevision(Base):
    __tablename__ = "knowledge_document_revisions"

    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "content_sha256",
            "chunker_version",
            name="uq_knowledge_revisions_document_hash_chunker",
        ),
        UniqueConstraint(
            "id",
            "document_id",
            name="uq_knowledge_revisions_id_document",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_documents.id"),
    )
    title: Mapped[str] = mapped_column(String(200))
    source_url: Mapped[str] = mapped_column(Text)
    content_sha256: Mapped[str] = mapped_column(CHAR(64))
    chunker_version: Mapped[str] = mapped_column(String(50))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"

    __table_args__ = (
        UniqueConstraint(
            "revision_id",
            "ordinal",
            name="uq_knowledge_chunks_revision_ordinal",
        ),
        CheckConstraint(
            "ordinal >= 0 AND start_word >= 0 AND end_word > start_word",
            name="ck_knowledge_chunks_valid_offsets",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    revision_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_document_revisions.id"),
    )
    ordinal: Mapped[int] = mapped_column()
    start_word: Mapped[int] = mapped_column()
    end_word: Mapped[int] = mapped_column()
    text: Mapped[str] = mapped_column(Text)


class KnowledgeChunkEmbedding(Base):
    __tablename__ = "knowledge_chunk_embeddings"

    chunk_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_chunks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    model_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(VECTOR(384))


class KnowledgePublication(Base):
    __tablename__ = "knowledge_publications"

    __table_args__ = (
        Index(
            "uq_knowledge_publications_current",
            "organisation_id",
            "product_version",
            unique=True,
            postgresql_where=sql_text("is_current"),
        ),
        UniqueConstraint(
            "id",
            "organisation_id",
            "product_version",
            name="uq_knowledge_publications_id_scope",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(
        ForeignKey("organisations.id"),
    )
    product_version: Mapped[str] = mapped_column(String(100))
    is_current: Mapped[bool] = mapped_column(
        server_default=sql_text("false"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class KnowledgePublicationDocument(Base):
    __tablename__ = "knowledge_publication_documents"

    __table_args__ = (
        ForeignKeyConstraint(
            ["publication_id", "organisation_id", "product_version"],
            [
                "knowledge_publications.id",
                "knowledge_publications.organisation_id",
                "knowledge_publications.product_version",
            ],
            name="fk_knowledge_pub_documents_publication_scope",
        ),
        ForeignKeyConstraint(
            ["document_id", "organisation_id", "product_version"],
            [
                "knowledge_documents.id",
                "knowledge_documents.organisation_id",
                "knowledge_documents.product_version",
            ],
            name="fk_knowledge_pub_documents_document_scope",
        ),
        ForeignKeyConstraint(
            ["revision_id", "document_id"],
            [
                "knowledge_document_revisions.id",
                "knowledge_document_revisions.document_id",
            ],
            name="fk_knowledge_pub_documents_revision_document",
        ),
    )

    publication_id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column()
    product_version: Mapped[str] = mapped_column(String(100))
    revision_id: Mapped[int] = mapped_column()
