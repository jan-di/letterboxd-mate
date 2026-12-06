"""watchlist, program and match caches, and the state of the cinema program action

Revision ID: 0024
Revises: 0023
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "letterboxd_watchlist",
        sa.Column("member_id", sa.String(32), primary_key=True),
        sa.Column("film_id", sa.String(32), primary_key=True),
    )
    op.create_table(
        "letterboxd_watchlist_sync",
        sa.Column("member_id", sa.String(32), primary_key=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "kinoheld_programs",
        sa.Column(
            "cinema_id",
            sa.String(32),
            sa.ForeignKey("kinoheld_cinemas.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "kinoheld_film_matches",
        sa.Column("movie_id", sa.String(32), primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("film_id", sa.String(32)),
        sa.Column("score", sa.Float()),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_kinoheld_film_matches_film_id", "kinoheld_film_matches", ["film_id"])
    op.create_table(
        "cinema_film_state",
        sa.Column(
            "set_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sets.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("letterboxd_id", sa.String(32), primary_key=True),
        sa.Column("film_id", sa.String(32), primary_key=True),
        sa.Column("cinema_ids", sa.ARRAY(sa.String(32)), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("cinema_film_state")
    op.drop_index("ix_kinoheld_film_matches_film_id", table_name="kinoheld_film_matches")
    op.drop_table("kinoheld_film_matches")
    op.drop_table("kinoheld_programs")
    op.drop_table("letterboxd_watchlist_sync")
    op.drop_table("letterboxd_watchlist")
