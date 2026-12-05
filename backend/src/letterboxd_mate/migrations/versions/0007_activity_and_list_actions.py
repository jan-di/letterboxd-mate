"""action types activity, track_list, track_dynamic_list; cached Letterboxd lists

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TYPES = "type IN ('cinema_program', 'activity', 'track_list', 'track_dynamic_list')"
ACTIVITY = (
    "activity_types IS NULL OR (cardinality(activity_types) >= 1"
    " AND activity_types <@ ARRAY['diary','review','watchlist','like','rating']::varchar[])"
)
SORT = (
    "sort IS NULL OR sort IN ('film_name','release_latest','release_earliest',"
    "'rating_high','rating_low','duration_longest','duration_shortest','popularity',"
    "'popularity_week','popularity_month','popularity_year')"
)
COMPARE = "cardinality(compare_with) >= 1 AND compare_with <@ ARRAY['watchlist']::varchar[]"
COMPARE_NULLABLE = f"compare_with IS NULL OR ({COMPARE})"


def upgrade() -> None:
    op.create_table(
        "letterboxd_lists",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("owner_username", sa.String(length=64), nullable=False),
        sa.Column("owner_display_name", sa.String(length=200), nullable=False),
        sa.Column("film_count", sa.Integer(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )

    # compare_with only belongs to cinema_program: nullable, no default.
    op.drop_constraint("ck_action_compare_with", "actions", type_="check")
    op.alter_column("actions", "compare_with", nullable=True, server_default=None)
    op.create_check_constraint("ck_action_compare_with", "actions", COMPARE_NULLABLE)

    op.add_column("actions", sa.Column("activity_types", postgresql.ARRAY(sa.String(length=16))))
    op.add_column(
        "actions",
        sa.Column(
            "list_id",
            sa.String(length=32),
            sa.ForeignKey("letterboxd_lists.id", ondelete="RESTRICT"),
        ),
    )
    op.add_column("actions", sa.Column("track_next_unwatched", sa.Boolean()))
    op.add_column("actions", sa.Column("show_rank", sa.Boolean()))
    op.add_column("actions", sa.Column("sort", sa.String(length=24)))
    op.add_column("actions", sa.Column("list_limit", sa.Integer()))
    op.create_index("ix_actions_list_id", "actions", ["list_id"])
    op.create_check_constraint("ck_action_activity_types", "actions", ACTIVITY)
    op.create_check_constraint("ck_action_sort", "actions", SORT)
    op.create_check_constraint(
        "ck_action_list_limit", "actions", "list_limit IS NULL OR list_limit BETWEEN 1 AND 1000"
    )

    op.drop_constraint("ck_action_type", "actions", type_="check")
    op.create_check_constraint("ck_action_type", "actions", TYPES)


def downgrade() -> None:
    op.execute("DELETE FROM actions WHERE type IN ('activity', 'track_list', 'track_dynamic_list')")
    op.drop_constraint("ck_action_type", "actions", type_="check")
    op.create_check_constraint("ck_action_type", "actions", "type IN ('cinema_program')")
    op.drop_constraint("ck_action_list_limit", "actions", type_="check")
    op.drop_constraint("ck_action_sort", "actions", type_="check")
    op.drop_constraint("ck_action_activity_types", "actions", type_="check")
    op.drop_index("ix_actions_list_id", table_name="actions")
    for column in (
        "list_limit",
        "sort",
        "show_rank",
        "track_next_unwatched",
        "list_id",
        "activity_types",
    ):
        op.drop_column("actions", column)
    op.drop_constraint("ck_action_compare_with", "actions", type_="check")
    op.alter_column("actions", "compare_with", nullable=False, server_default="{watchlist}")
    op.create_check_constraint("ck_action_compare_with", "actions", COMPARE)
    op.drop_table("letterboxd_lists")
