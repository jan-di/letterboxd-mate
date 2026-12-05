"""activity caches and state

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "letterboxd_film_stats",
        sa.Column("film_id", sa.String(length=32), primary_key=True),
        sa.Column("rating", sa.Float(), nullable=True),
        sa.Column("watches", sa.Integer(), nullable=False),
        sa.Column("likes", sa.Integer(), nullable=False),
        sa.Column("reviews", sa.Integer(), nullable=False),
        sa.Column("histogram", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "letterboxd_activity",
        sa.Column("member_id", sa.String(length=32), primary_key=True),
        sa.Column("when_created", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("type", sa.String(length=16), primary_key=True),
        sa.Column("film_id", sa.String(length=32), primary_key=True),
        sa.Column("data", postgresql.JSONB(), nullable=False),
    )
    op.create_table(
        "letterboxd_activity_sync",
        sa.Column("member_id", sa.String(length=32), primary_key=True),
        sa.Column("newest_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column(
        "action_user_state",
        sa.Column("latest_activity_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("action_user_state", "latest_activity_at")
    op.drop_table("letterboxd_activity_sync")
    op.drop_table("letterboxd_activity")
    op.drop_table("letterboxd_film_stats")
