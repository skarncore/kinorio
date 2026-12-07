"""вид загрузки: пак или ручная проверка

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-16
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "pack_downloads",
        sa.Column("kind", sa.String(length=20), nullable=False, server_default="pack"),
    )


def downgrade() -> None:
    op.drop_column("pack_downloads", "kind")
