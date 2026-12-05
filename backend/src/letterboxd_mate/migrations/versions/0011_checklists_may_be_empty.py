"""compare_with and activity_types may be empty

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

COMPARE = "compare_with <@ ARRAY['watchlist']::varchar[]"
ACTIVITY = "activity_types <@ ARRAY['diary','review','watchlist','like','rating']::varchar[]"


def upgrade() -> None:
    op.drop_constraint("ck_action_compare_with", "actions", type_="check")
    op.create_check_constraint(
        "ck_action_compare_with", "actions", f"compare_with IS NULL OR {COMPARE}"
    )
    op.drop_constraint("ck_action_activity_types", "actions", type_="check")
    op.create_check_constraint(
        "ck_action_activity_types", "actions", f"activity_types IS NULL OR {ACTIVITY}"
    )


def downgrade() -> None:
    # Empty selections cannot be expressed any more: they fall back to all options.
    op.execute(
        "UPDATE actions SET compare_with = '{watchlist}' WHERE cardinality(compare_with) = 0"
    )
    op.execute(
        "UPDATE actions SET activity_types = '{diary,review,watchlist,like,rating}'"
        " WHERE cardinality(activity_types) = 0"
    )
    op.drop_constraint("ck_action_activity_types", "actions", type_="check")
    op.create_check_constraint(
        "ck_action_activity_types",
        "actions",
        f"activity_types IS NULL OR (cardinality(activity_types) >= 1 AND {ACTIVITY})",
    )
    op.drop_constraint("ck_action_compare_with", "actions", type_="check")
    op.create_check_constraint(
        "ck_action_compare_with",
        "actions",
        f"compare_with IS NULL OR (cardinality(compare_with) >= 1 AND {COMPARE})",
    )
