"""загрузки из паков

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-15
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "pack_downloads",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("request_id", sa.String(length=32), nullable=True),
        sa.Column("title_id", sa.String(length=32), nullable=False),
        sa.Column("tmdb_id", sa.Integer(), nullable=False),
        sa.Column("torrent_hash", sa.String(length=64), nullable=False),
        sa.Column("torrent_name", sa.String(length=300), nullable=False),
        sa.Column("indexer", sa.String(length=100), nullable=False),
        sa.Column("file_path", sa.String(length=500), nullable=True),
        sa.Column("file_index", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["requests.id"]),
        sa.ForeignKeyConstraint(["title_id"], ["titles.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_pack_downloads_title_id", "pack_downloads", ["title_id"])
    op.create_index("ix_pack_downloads_tmdb_id", "pack_downloads", ["tmdb_id"])
    op.create_index("ix_pack_downloads_torrent_hash", "pack_downloads", ["torrent_hash"])


def downgrade() -> None:
    op.drop_table("pack_downloads")
