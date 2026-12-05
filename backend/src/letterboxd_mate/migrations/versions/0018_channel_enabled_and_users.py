"""channels can be disabled and restricted to Letterboxd users

Revision ID: 0018
Revises: 0017
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "channels", sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False)
    )
    op.add_column(
        "channels",
        sa.Column("users_restricted", sa.Boolean(), server_default="false", nullable=False),
    )
    op.create_table(
        "channel_letterboxd_users",
        sa.Column(
            "channel_id",
            sa.UUID(),
            sa.ForeignKey("channels.id", ondelete="CASCADE"),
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
        "ix_channel_letterboxd_users_letterboxd_id", "channel_letterboxd_users", ["letterboxd_id"]
    )


def downgrade() -> None:
    op.drop_table("channel_letterboxd_users")
    op.drop_column("channels", "users_restricted")
    op.drop_column("channels", "enabled")
