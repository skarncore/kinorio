"""одна открытая заявка на тайтл

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-15
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OPEN = "status IN ('requested','searching','downloading','available')"


def upgrade() -> None:
    op.create_index(
        "uq_requests_active_title",
        "requests",
        ["title_id"],
        unique=True,
        sqlite_where=sa.text(OPEN),
        postgresql_where=sa.text(OPEN),
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_requests_active_title", table_name="requests", if_exists=True
    )
