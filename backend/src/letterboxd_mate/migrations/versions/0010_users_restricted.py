"""explicit restriction flag: a restriction may be empty

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "actions",
        sa.Column("users_restricted", sa.Boolean(), server_default="false", nullable=False),
    )
    op.execute(
        "UPDATE actions SET users_restricted = true"
        " WHERE id IN (SELECT action_id FROM action_letterboxd_users)"
    )


def downgrade() -> None:
    # Restrictions to nobody cannot be expressed any more: they fall back to all users.
    op.drop_column("actions", "users_restricted")
