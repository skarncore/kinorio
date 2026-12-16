"""признак аниме и язык оригинала у тайтла

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-19
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # NULL означает «ещё не считали»: старые записи добирает фоновый проход
    op.add_column(
        "titles", sa.Column("original_language", sa.String(length=8), nullable=True)
    )
    op.add_column("titles", sa.Column("is_anime", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("titles", "is_anime")
    op.drop_column("titles", "original_language")
