"""Add knowledge chunk embeddings

Revision ID: 7b177b31017d
Revises: f9c6bcf2329c
Create Date: 2026-12-18 20:45:14.397515

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import VECTOR

# revision identifiers, used by Alembic.
revision: str = '7b177b31017d'
down_revision: Union[str, Sequence[str], None] = 'f9c6bcf2329c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "knowledge_chunk_embeddings",
        sa.Column("chunk_id", sa.Integer(), nullable=False),
        sa.Column("model_key", sa.String(length=100), nullable=False),
        sa.Column("embedding", VECTOR(384), nullable=False),
        sa.ForeignKeyConstraint(
            ["chunk_id"], ["knowledge_chunks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("chunk_id", "model_key"),
    )


def downgrade() -> None:
    op.drop_table("knowledge_chunk_embeddings")
