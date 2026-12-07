"""indexer diagnostics events

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-07
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "indexer_events",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("tmdb_id", sa.Integer(), nullable=False),
        sa.Column("media_type", sa.String(length=10), nullable=False),
        sa.Column("title_name", sa.String(length=300), nullable=False),
        sa.Column("stage", sa.String(length=20), nullable=False),
        sa.Column("reason_code", sa.String(length=40), nullable=False),
        sa.Column("message", sa.String(length=500), nullable=True),
        sa.Column("indexer", sa.String(length=120), nullable=True),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.Column("occurrences", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint(
            "tmdb_id", "media_type", "stage", "reason_code",
            name="uq_indexer_event",
        ),
    )
    op.create_index("ix_indexer_events_tmdb_id", "indexer_events", ["tmdb_id"])
    op.create_index("ix_indexer_events_reason_code", "indexer_events", ["reason_code"])
    op.create_index("ix_indexer_events_last_seen_at", "indexer_events", ["last_seen_at"])


def downgrade() -> None:
    op.drop_index("ix_indexer_events_last_seen_at", table_name="indexer_events")
    op.drop_index("ix_indexer_events_reason_code", table_name="indexer_events")
    op.drop_index("ix_indexer_events_tmdb_id", table_name="indexer_events")
    op.drop_table("indexer_events")
