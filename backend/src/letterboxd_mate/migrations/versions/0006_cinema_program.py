"""rename cinema_watchlist to cinema_program, add compare_with

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_action_type", "actions", type_="check")
    op.execute("UPDATE actions SET type = 'cinema_program' WHERE type = 'cinema_watchlist'")
    op.create_check_constraint("ck_action_type", "actions", "type IN ('cinema_program')")
    op.add_column(
        "actions",
        sa.Column(
            "compare_with",
            postgresql.ARRAY(sa.String(length=16)),
            server_default="{watchlist}",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_action_compare_with",
        "actions",
        "cardinality(compare_with) >= 1 AND compare_with <@ ARRAY['watchlist']::varchar[]",
    )


def downgrade() -> None:
    op.drop_constraint("ck_action_compare_with", "actions", type_="check")
    op.drop_column("actions", "compare_with")
    op.drop_constraint("ck_action_type", "actions", type_="check")
    op.execute("UPDATE actions SET type = 'cinema_watchlist' WHERE type = 'cinema_program'")
    op.create_check_constraint("ck_action_type", "actions", "type IN ('cinema_watchlist')")
