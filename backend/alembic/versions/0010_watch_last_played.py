"""watch last played date

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-08
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("watch_progress") as batch:
        batch.add_column(sa.Column("last_played_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("watch_progress") as batch:
        batch.drop_column("last_played_at")
