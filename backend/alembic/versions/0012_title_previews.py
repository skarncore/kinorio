"""title previews

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-15
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "title_previews",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("tmdb_id", sa.Integer(), nullable=False),
        sa.Column("media_type", sa.String(length=16), nullable=False, server_default="movie"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("source_key", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("manifest_json", sa.JSON(), nullable=False),
        sa.Column("fingerprint", sa.String(length=128), nullable=True),
        sa.Column("file_name", sa.String(length=120), nullable=True),
        sa.Column("duration", sa.Float(), nullable=True),
        sa.Column("segments_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tmdb_id", "media_type", name="uq_title_previews_tmdb"),
    )
    op.create_index("ix_title_previews_tmdb_id", "title_previews", ["tmdb_id"])
    op.create_index("ix_title_previews_status", "title_previews", ["status"])


def downgrade() -> None:
    op.drop_index("ix_title_previews_status", table_name="title_previews")
    op.drop_index("ix_title_previews_tmdb_id", table_name="title_previews")
    op.drop_table("title_previews")
