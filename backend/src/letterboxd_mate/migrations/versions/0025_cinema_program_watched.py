"""watched films for the cinema program: cache, minimum rating, state per source

Revision ID: 0025
Revises: 0024
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "letterboxd_watched",
        sa.Column("member_id", sa.String(32), primary_key=True),
        sa.Column("film_id", sa.String(32), primary_key=True),
        sa.Column("rating", sa.Float()),
    )
    op.create_table(
        "letterboxd_watched_sync",
        sa.Column("member_id", sa.String(32), primary_key=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column("actions", sa.Column("min_rating", sa.Float()))
    op.create_check_constraint(
        "ck_action_min_rating",
        "actions",
        "min_rating IS NULL OR (min_rating BETWEEN 0.5 AND 5"
        " AND (min_rating * 2) = floor(min_rating * 2))",
    )
    op.drop_constraint("ck_action_compare_with", "actions", type_="check")
    op.create_check_constraint(
        "ck_action_compare_with",
        "actions",
        "compare_with IS NULL OR compare_with <@ ARRAY['watchlist','watched']::varchar[]",
    )
    op.add_column(
        "cinema_film_state",
        sa.Column("source", sa.String(16), nullable=False, server_default="watchlist"),
    )
    op.drop_constraint("cinema_film_state_pkey", "cinema_film_state", type_="primary")
    op.create_primary_key(
        "cinema_film_state_pkey",
        "cinema_film_state",
        ["set_id", "letterboxd_id", "film_id", "source"],
    )
    op.alter_column("cinema_film_state", "source", server_default=None)


def downgrade() -> None:
    op.execute("DELETE FROM cinema_film_state WHERE source <> 'watchlist'")
    op.drop_constraint("cinema_film_state_pkey", "cinema_film_state", type_="primary")
    op.create_primary_key(
        "cinema_film_state_pkey", "cinema_film_state", ["set_id", "letterboxd_id", "film_id"]
    )
    op.drop_column("cinema_film_state", "source")
    op.execute("UPDATE actions SET compare_with = array_remove(compare_with, 'watched')")
    op.drop_constraint("ck_action_compare_with", "actions", type_="check")
    op.create_check_constraint(
        "ck_action_compare_with",
        "actions",
        "compare_with IS NULL OR compare_with <@ ARRAY['watchlist']::varchar[]",
    )
    op.drop_constraint("ck_action_min_rating", "actions", type_="check")
    op.drop_column("actions", "min_rating")
    op.drop_table("letterboxd_watched_sync")
    op.drop_table("letterboxd_watched")
