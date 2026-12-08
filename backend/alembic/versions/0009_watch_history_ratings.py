"""watch history, ratings 0-10 and rating prompts

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-08
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("ratings") as batch:
        batch.alter_column(
            "title_id", existing_type=sa.String(length=32), nullable=True
        )
        batch.add_column(sa.Column("tmdb_id", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column("media_type", sa.String(length=10), nullable=False, server_default="movie")
        )
        batch.add_column(
            sa.Column("season", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(sa.Column("updated_at", sa.DateTime(), nullable=True))
    op.execute(
        "UPDATE ratings SET tmdb_id = ("
        "SELECT tmdb_id FROM titles WHERE titles.id = ratings.title_id)"
    )
    op.execute(
        "UPDATE ratings SET media_type = COALESCE(("
        "SELECT media_type FROM titles WHERE titles.id = ratings.title_id), 'movie')"
    )
    op.execute("UPDATE ratings SET value = 0 WHERE value < 0")
    op.execute("UPDATE ratings SET updated_at = created_at WHERE updated_at IS NULL")
    op.create_index("ix_ratings_tmdb_id", "ratings", ["tmdb_id"])
    op.create_index(
        "uq_rating_subject",
        "ratings",
        ["user_id", "tmdb_id", "media_type", "season"],
        unique=True,
    )

    with op.batch_alter_table("watch_progress") as batch:
        batch.add_column(
            sa.Column("play_count", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column("title", sa.String(length=300), nullable=False, server_default="")
        )
        batch.add_column(sa.Column("year", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("poster_path", sa.String(length=255), nullable=True))

    op.create_table(
        "rating_prompts",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("tmdb_id", sa.Integer(), nullable=False),
        sa.Column("media_type", sa.String(length=10), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("dismissed_at", sa.DateTime(), nullable=True),
        sa.Column("snoozed_until", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.UniqueConstraint(
            "user_id", "tmdb_id", "media_type", "season", name="uq_rating_prompt"
        ),
    )
    op.create_index("ix_rating_prompts_user_id", "rating_prompts", ["user_id"])
    op.create_index("ix_rating_prompts_tmdb_id", "rating_prompts", ["tmdb_id"])


def downgrade() -> None:
    op.drop_index("ix_rating_prompts_tmdb_id", table_name="rating_prompts")
    op.drop_index("ix_rating_prompts_user_id", table_name="rating_prompts")
    op.drop_table("rating_prompts")
    with op.batch_alter_table("watch_progress") as batch:
        batch.drop_column("poster_path")
        batch.drop_column("year")
        batch.drop_column("title")
        batch.drop_column("play_count")
    op.drop_index("uq_rating_subject", table_name="ratings")
    op.drop_index("ix_ratings_tmdb_id", table_name="ratings")
    with op.batch_alter_table("ratings") as batch:
        batch.drop_column("updated_at")
        batch.drop_column("season")
        batch.drop_column("media_type")
        batch.drop_column("tmdb_id")
        batch.alter_column(
            "title_id", existing_type=sa.String(length=32), nullable=False
        )
