"""качество в заявке

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-15
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("requests") as batch:
        batch.add_column(
            sa.Column(
                "quality",
                sa.String(length=10),
                nullable=False,
                server_default="1080p",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("requests") as batch:
        batch.drop_column("quality")
