"""Index filtered ticket lists and dashboard counts

Revision ID: 361c0597aa1c
Revises: 72a20a88d324
Create Date: 2026-12-20 15:00:11.669363

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '361c0597aa1c'
down_revision: Union[str, Sequence[str], None] = '72a20a88d324'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_tickets_org_status_priority_category_created_id",
        "tickets",
        [
            "organisation_id",
            "status",
            "priority",
            "category",
            sa.text("created_at DESC"),
            sa.text("id DESC"),
        ],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_tickets_org_status_priority_category_created_id",
        table_name="tickets",
    )
