"""Record author role on ticket comments

Revision ID: 8ca241dc4b21
Revises: 7b177b31017d
Create Date: 2026-12-20 00:30:35.316250

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8ca241dc4b21'
down_revision: Union[str, Sequence[str], None] = '7b177b31017d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "comments",
        sa.Column("author_role", sa.String(length=20), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("comments", "author_role")
