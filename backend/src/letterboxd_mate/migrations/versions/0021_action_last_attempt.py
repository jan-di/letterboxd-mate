"""remember the outcome of the last run of an action

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("actions", sa.Column("last_attempt_at", sa.DateTime(timezone=True)))
    op.add_column("actions", sa.Column("last_ok", sa.Boolean()))
    op.add_column("actions", sa.Column("last_error", sa.String(length=300)))


def downgrade() -> None:
    op.drop_column("actions", "last_error")
    op.drop_column("actions", "last_ok")
    op.drop_column("actions", "last_attempt_at")
