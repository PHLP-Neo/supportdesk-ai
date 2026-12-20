"""Add organisation resolution webhook destination

Revision ID: 72a20a88d324
Revises: 8ca241dc4b21
Create Date: 2026-12-20 10:08:20.982698

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '72a20a88d324'
down_revision: Union[str, Sequence[str], None] = '8ca241dc4b21'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "organisations",
        sa.Column(
            "resolution_webhook_destination", sa.String(length=40), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("organisations", "resolution_webhook_destination")
