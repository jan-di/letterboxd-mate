"""per-action restriction to Letterboxd users

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "action_letterboxd_users",
        sa.Column(
            "action_id",
            sa.UUID(),
            sa.ForeignKey("actions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "letterboxd_id",
            sa.String(length=32),
            sa.ForeignKey("letterboxd_users.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        op.f("ix_action_letterboxd_users_letterboxd_id"),
        "action_letterboxd_users",
        ["letterboxd_id"],
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_action_letterboxd_users_letterboxd_id"), table_name="action_letterboxd_users"
    )
    op.drop_table("action_letterboxd_users")
